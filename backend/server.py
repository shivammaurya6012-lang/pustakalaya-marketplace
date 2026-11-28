import json
import os
import re
import secrets
import sqlite3
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from auth import create_token, hash_password, verify_password, verify_token
from razorpay_service import create_razorpay_order, get_razorpay_config, verify_razorpay_signature
from seed import init_and_seed

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("DB_PATH", str(BASE_DIR / "backend" / "pustakalaya.db"))
FRONTEND_FILE = BASE_DIR / "frontend" / "index.html"
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")

VALID_CONDITIONS = {"New", "Like New", "Very Good", "Good", "Acceptable"}
VALID_ORDER_STATUSES = {"placed", "confirmed", "packed", "shipped", "delivered", "cancelled"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PINCODE_RE = re.compile(r"^\d{6}$")


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


class MarketplaceHandler(BaseHTTPRequestHandler):
    server_version = "PustakalayaHTTP/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep server output clean

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                return None, "Request body must be a JSON object"
            return data, None
        except Exception:
            return None, "Invalid JSON payload"

    def _current_user(self) -> Optional[Dict[str, Any]]:
        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return None
        token = auth_header[7:].strip()
        claims = verify_token(token)
        if not claims:
            return None
        conn = get_db()
        user = conn.execute(
            "SELECT id, name, email, role, phone, city, state, pincode, bio, is_active, created_at FROM users WHERE id = ?",
            (claims["sub"],),
        ).fetchone()
        conn.close()
        if not user or not user["is_active"]:
            return None
        return dict(user)

    def _require_auth(self, roles: Optional[set] = None) -> Optional[Dict[str, Any]]:
        user = self._current_user()
        if not user:
            self._json(401, {"error": "Authentication required"})
            return None
        if roles and user["role"] not in roles:
            self._json(403, {"error": "Insufficient permissions for this action"})
            return None
        return user

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/" and FRONTEND_FILE.exists():
            html = FRONTEND_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if path == "/api/health":
            cfg = get_razorpay_config()
            self._json(200, {
                "status": "ok",
                "database": "sqlite3",
                "payment_provider": "razorpay",
                "payment_mode": cfg["mode"],
                "razorpay_configured": cfg["configured"],
                "cod_enabled": cfg["cod_enabled"],
                "cod_fee_inr": cfg["cod_fee_inr"],
            })
            return

        if path == "/api/auth/me":
            user = self._require_auth()
            if user:
                self._json(200, {"user": user})
            return

        if path == "/api/categories":
            conn = get_db()
            rows = conn.execute(
                """SELECT c.*, COUNT(b.id) AS book_count
                   FROM categories c
                   LEFT JOIN books b ON b.category_id = c.id AND b.is_available = 1
                   GROUP BY c.id ORDER BY c.name ASC"""
            ).fetchall()
            conn.close()
            self._json(200, {"categories": [dict(r) for r in rows]})
            return

        if path == "/api/books":
            self._handle_list_books(qs)
            return

        if re.fullmatch(r"/api/books/\d+", path):
            book_id = int(path.split("/")[-1])
            self._handle_get_book(book_id)
            return

        if path == "/api/cart":
            user = self._require_auth()
            if not user:
                return
            conn = get_db()
            items = conn.execute(
                """SELECT ci.id, ci.quantity, b.*, c.name AS category_name, u.name AS seller_name, u.city AS seller_city
                   FROM cart_items ci
                   JOIN books b ON b.id = ci.book_id
                   JOIN categories c ON c.id = b.category_id
                   JOIN users u ON u.id = b.seller_id
                   WHERE ci.user_id = ?""",
                (user["id"],),
            ).fetchall()
            conn.close()
            self._json(200, {"items": [dict(r) for r in items]})
            return

        if path == "/api/wishlist":
            user = self._require_auth()
            if not user:
                return
            conn = get_db()
            items = conn.execute(
                """SELECT b.*, c.name AS category_name, u.name AS seller_name, u.city AS seller_city
                   FROM wishlist_items wi
                   JOIN books b ON b.id = wi.book_id
                   JOIN categories c ON c.id = b.category_id
                   JOIN users u ON u.id = b.seller_id
                   WHERE wi.user_id = ? ORDER BY wi.created_at DESC""",
                (user["id"],),
            ).fetchall()
            conn.close()
            self._json(200, {"items": [dict(r) for r in items]})
            return

        if path == "/api/orders/my":
            user = self._require_auth()
            if not user:
                return
            conn = get_db()
            orders = conn.execute("SELECT * FROM orders WHERE buyer_id = ? ORDER BY created_at DESC", (user["id"],)).fetchall()
            result = []
            for o in orders:
                od = dict(o)
                items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (o["id"],)).fetchall()
                od["items"] = [dict(i) for i in items]
                result.append(od)
            conn.close()
            self._json(200, {"orders": result})
            return

        if path == "/api/seller/orders":
            user = self._require_auth({"seller", "admin"})
            if not user:
                return
            conn = get_db()
            rows = conn.execute(
                """SELECT oi.*, o.order_number, o.shipping_name, o.shipping_city, o.shipping_state,
                          o.payment_method, o.payment_status, o.created_at AS order_date
                   FROM order_items oi
                   JOIN orders o ON o.id = oi.order_id
                   WHERE oi.seller_id = ?
                   ORDER BY o.created_at DESC""",
                (user["id"],),
            ).fetchall()
            conn.close()
            self._json(200, {"order_items": [dict(r) for r in rows]})
            return

        if path == "/api/admin/overview":
            user = self._require_auth({"admin"})
            if not user:
                return
            self._handle_admin_overview()
            return

        self._json(404, {"error": "Endpoint not found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        data, err = self._read_json()
        if err:
            self._json(400, {"error": err})
            return
        assert data is not None

        if path == "/api/auth/register":
            self._handle_register(data)
            return
        if path == "/api/auth/login":
            self._handle_login(data)
            return
        if path == "/api/categories":
            user = self._require_auth({"admin"})
            if user:
                self._handle_create_category(data)
            return
        if path == "/api/books":
            user = self._require_auth({"seller", "admin", "buyer"})
            if user:
                self._handle_create_book(user, data)
            return
        if path == "/api/cart":
            user = self._require_auth()
            if user:
                self._handle_add_cart(user, data)
            return
        if path == "/api/wishlist/toggle":
            user = self._require_auth()
            if user:
                self._handle_toggle_wishlist(user, data)
            return
        if path == "/api/orders":
            user = self._require_auth()
            if user:
                self._handle_create_order(user, data)
            return
        if path == "/api/payments/razorpay/verify":
            user = self._require_auth()
            if user:
                self._handle_verify_payment(user, data)
            return

        self._json(404, {"error": "Endpoint not found"})

    def do_PUT(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        data, err = self._read_json()
        if err:
            self._json(400, {"error": err})
            return
        assert data is not None

        if path == "/api/profile":
            user = self._require_auth()
            if not user:
                return
            name = (data.get("name") or user["name"]).strip()
            if len(name) < 2:
                self._json(400, {"error": "Name must be at least 2 characters"})
                return
            conn = get_db()
            conn.execute(
                "UPDATE users SET name=?, phone=?, city=?, state=?, pincode=?, bio=? WHERE id=?",
                (
                    name,
                    (data.get("phone") or "").strip(),
                    (data.get("city") or "").strip(),
                    (data.get("state") or "").strip(),
                    (data.get("pincode") or "").strip(),
                    (data.get("bio") or "").strip(),
                    user["id"],
                ),
            )
            conn.commit()
            updated = row_to_dict(conn.execute("SELECT id, name, email, role, phone, city, state, pincode, bio, is_active FROM users WHERE id=?", (user["id"],)).fetchone())
            conn.close()
            self._json(200, {"user": updated})
            return

        if re.fullmatch(r"/api/books/\d+", path):
            user = self._require_auth({"seller", "admin"})
            if user:
                self._handle_update_book(user, int(path.split("/")[-1]), data)
            return

        self._json(404, {"error": "Endpoint not found"})

    def do_PATCH(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        data, err = self._read_json()
        if err:
            self._json(400, {"error": err})
            return
        assert data is not None

        if re.fullmatch(r"/api/seller/orders/\d+", path):
            user = self._require_auth({"seller", "admin"})
            if not user:
                return
            item_id = int(path.split("/")[-1])
            status = data.get("item_status")
            if status not in VALID_ORDER_STATUSES:
                self._json(400, {"error": "Invalid order item status"})
                return
            conn = get_db()
            item = conn.execute("SELECT * FROM order_items WHERE id = ?", (item_id,)).fetchone()
            if not item:
                conn.close()
                self._json(404, {"error": "Order item not found"})
                return
            if user["role"] != "admin" and item["seller_id"] != user["id"]:
                conn.close()
                self._json(403, {"error": "Cannot modify another seller's order"})
                return
            conn.execute("UPDATE order_items SET item_status = ? WHERE id = ?", (status, item_id))
            conn.execute("UPDATE orders SET order_status = ?, updated_at = datetime('now') WHERE id = ?", (status, item["order_id"]))
            conn.commit()
            conn.close()
            self._json(200, {"message": "Order status updated", "item_status": status})
            return

        if re.fullmatch(r"/api/admin/users/\d+", path):
            user = self._require_auth({"admin"})
            if not user:
                return
            target_id = int(path.split("/")[-1])
            conn = get_db()
            if "is_active" in data:
                conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if data["is_active"] else 0, target_id))
            if "role" in data and data["role"] in {"buyer", "seller", "admin"}:
                conn.execute("UPDATE users SET role = ? WHERE id = ?", (data["role"], target_id))
            conn.commit()
            conn.close()
            self._json(200, {"message": "User updated"})
            return

        if re.fullmatch(r"/api/admin/orders/\d+", path):
            user = self._require_auth({"admin"})
            if not user:
                return
            order_id = int(path.split("/")[-1])
            status = data.get("order_status")
            if status not in VALID_ORDER_STATUSES:
                self._json(400, {"error": "Invalid order status"})
                return
            conn = get_db()
            conn.execute("UPDATE orders SET order_status = ?, updated_at = datetime('now') WHERE id = ?", (status, order_id))
            conn.execute("UPDATE order_items SET item_status = ? WHERE order_id = ?", (status, order_id))
            conn.commit()
            conn.close()
            self._json(200, {"message": "Order updated"})
            return

        self._json(404, {"error": "Endpoint not found"})

    def do_DELETE(self) -> None:
        path = urllib.parse.urlparse(self.path).path.rstrip("/")

        if re.fullmatch(r"/api/books/\d+", path):
            user = self._require_auth({"seller", "admin"})
            if not user:
                return
            book_id = int(path.split("/")[-1])
            conn = get_db()
            book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
            if not book:
                conn.close()
                self._json(404, {"error": "Book not found"})
                return
            if user["role"] != "admin" and book["seller_id"] != user["id"]:
                conn.close()
                self._json(403, {"error": "Cannot delete another seller's listing"})
                return
            conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
            conn.commit()
            conn.close()
            self._json(200, {"message": "Listing removed"})
            return

        if re.fullmatch(r"/api/cart/\d+", path):
            user = self._require_auth()
            if not user:
                return
            book_id = int(path.split("/")[-1])
            conn = get_db()
            conn.execute("DELETE FROM cart_items WHERE user_id = ? AND book_id = ?", (user["id"], book_id))
            conn.commit()
            conn.close()
            self._json(200, {"message": "Removed from cart"})
            return

        if re.fullmatch(r"/api/categories/\d+", path):
            user = self._require_auth({"admin"})
            if not user:
                return
            cat_id = int(path.split("/")[-1])
            conn = get_db()
            try:
                conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))
                conn.commit()
                self._json(200, {"message": "Category deleted"})
            except sqlite3.IntegrityError:
                self._json(409, {"error": "Category has active books and cannot be deleted"})
            finally:
                conn.close()
            return

        self._json(404, {"error": "Endpoint not found"})

    # --- Handlers ---
    def _handle_register(self, data: Dict[str, Any]) -> None:
        name = (data.get("name") or "").strip()
        email = (data.get("email") or "").strip().lower()
        password = data.get("password") or ""
        role = data.get("role", "buyer")
        if role not in {"buyer", "seller"}:
            role = "buyer"

        if len(name) < 2:
            self._json(400, {"error": "Name must be at least 2 characters"})
            return
        if not EMAIL_RE.match(email):
            self._json(400, {"error": "Valid email address is required"})
            return
        if len(password) < 6:
            self._json(400, {"error": "Password must be at least 6 characters"})
            return

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (name, email, password_hash, role, city, state, pincode, phone) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    email,
                    hash_password(password),
                    role,
                    (data.get("city") or "").strip(),
                    (data.get("state") or "").strip(),
                    (data.get("pincode") or "").strip(),
                    (data.get("phone") or "").strip(),
                ),
            )
            conn.commit()
            user = dict(conn.execute("SELECT id, name, email, role, phone, city, state, pincode, bio FROM users WHERE email = ?", (email,)).fetchone())
            token = create_token(user["id"], user["email"], user["role"])
            self._json(201, {"token": token, "user": user})
        except sqlite3.IntegrityError:
            self._json(409, {"error": "An account with this email already exists"})
        finally:
            conn.close()

    def _handle_login(self, data: Dict[str, Any]) -> None:
        email = (data.get("email") or "").strip().lower()
        password = data.get("password") or ""
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()
        if not user or not verify_password(password, user["password_hash"]):
            self._json(401, {"error": "Invalid email or password"})
            return
        if not user["is_active"]:
            self._json(403, {"error": "Account is suspended. Contact admin."})
            return
        token = create_token(user["id"], user["email"], user["role"])
        safe_user = {k: user[k] for k in ("id", "name", "email", "role", "phone", "city", "state", "pincode", "bio")}
        self._json(200, {"token": token, "user": safe_user})

    def _handle_list_books(self, qs: Dict[str, Any]) -> None:
        q = (qs.get("q", [""])[0]).strip()
        category = (qs.get("category", [""])[0]).strip()
        condition = (qs.get("condition", [""])[0]).strip()
        listing_type = (qs.get("listing_type", [""])[0]).strip()
        sort = (qs.get("sort", ["newest"])[0]).strip()

        where = ["1=1"]
        params = []
        if q:
            where.append("(b.title LIKE ? OR b.author LIKE ? OR b.isbn LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if category:
            where.append("c.slug = ?")
            params.append(category)
        if condition in VALID_CONDITIONS:
            where.append("b.condition = ?")
            params.append(condition)
        if listing_type in {"new", "used"}:
            where.append("b.listing_type = ?")
            params.append(listing_type)
        if qs.get("available_only", [""])[0] == "true":
            where.append("b.is_available = 1 AND b.stock_qty > 0")

        order_map = {
            "newest": "b.created_at DESC",
            "price_asc": "b.price_inr ASC",
            "price_desc": "b.price_inr DESC",
            "bestsellers": "b.sales_count DESC",
        }
        order_sql = order_map.get(sort, "b.created_at DESC")

        conn = get_db()
        rows = conn.execute(
            f"""SELECT b.*, c.name AS category_name, c.slug AS category_slug,
                       u.name AS seller_name, u.city AS seller_city, u.state AS seller_state
                FROM books b
                JOIN categories c ON c.id = b.category_id
                JOIN users u ON u.id = b.seller_id
                WHERE {' AND '.join(where)}
                ORDER BY {order_sql}""",
            params,
        ).fetchall()
        conn.close()
        self._json(200, {"books": [dict(r) for r in rows]})

    def _handle_get_book(self, book_id: int) -> None:
        conn = get_db()
        row = conn.execute(
            """SELECT b.*, c.name AS category_name, c.slug AS category_slug,
                      u.name AS seller_name, u.city AS seller_city, u.state AS seller_state, u.bio AS seller_bio
               FROM books b
               JOIN categories c ON c.id = b.category_id
               JOIN users u ON u.id = b.seller_id
               WHERE b.id = ?""",
            (book_id,),
        ).fetchone()
        conn.close()
        if not row:
            self._json(404, {"error": "Book not found"})
            return
        self._json(200, {"book": dict(row)})

    def _handle_create_category(self, data: Dict[str, Any]) -> None:
        name = (data.get("name") or "").strip()
        if len(name) < 2:
            self._json(400, {"error": "Category name required"})
            return
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO categories (name, slug, description, icon) VALUES (?, ?, ?, ?)",
                (name, slug, (data.get("description") or "").strip(), data.get("icon") or "book-open"),
            )
            conn.commit()
            cat = dict(conn.execute("SELECT * FROM categories WHERE slug = ?", (slug,)).fetchone())
            self._json(201, {"category": cat})
        except sqlite3.IntegrityError:
            self._json(409, {"error": "Category already exists"})
        finally:
            conn.close()

    def _handle_create_book(self, user: Dict[str, Any], data: Dict[str, Any]) -> None:
        title = (data.get("title") or "").strip()
        author = (data.get("author") or "").strip()
        isbn = re.sub(r"[^0-9Xx]", "", data.get("isbn") or "")
        condition = data.get("condition")
        description = (data.get("description") or "").strip()
        try:
            price = float(data.get("price_inr", 0))
            mrp = float(data["original_mrp_inr"]) if data.get("original_mrp_inr") else None
            stock = int(data.get("stock_qty", 1))
            category_id = int(data.get("category_id", 0))
        except (TypeError, ValueError):
            self._json(400, {"error": "Invalid numeric fields"})
            return

        if len(title) < 2 or len(author) < 2:
            self._json(400, {"error": "Title and author are required"})
            return
        if len(isbn) not in (10, 13):
            self._json(400, {"error": "ISBN must be 10 or 13 digits"})
            return
        if condition not in VALID_CONDITIONS:
            self._json(400, {"error": "Invalid book condition"})
            return
        if price <= 0 or (mrp is not None and mrp < price):
            self._json(400, {"error": "Price must be positive and not exceed MRP"})
            return
        if stock < 0:
            self._json(400, {"error": "Stock cannot be negative"})
            return

        listing_type = "new" if condition == "New" else "used"
        conn = get_db()
        # Upgrade buyer to seller automatically if they list a used book
        if user["role"] == "buyer":
            conn.execute("UPDATE users SET role = 'seller' WHERE id = ?", (user["id"],))
        conn.execute(
            """INSERT INTO books (seller_id, category_id, title, author, isbn, price_inr, original_mrp_inr,
               condition, listing_type, description, image_url, stock_qty, is_available)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user["id"], category_id, title, author, isbn, price, mrp, condition, listing_type, description or "Listed by community seller.", data.get("image_url") or "", stock, 1 if stock > 0 else 0),
        )
        conn.commit()
        book_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        book = dict(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
        conn.close()
        self._json(201, {"book": book})

    def _handle_update_book(self, user: Dict[str, Any], book_id: int, data: Dict[str, Any]) -> None:
        conn = get_db()
        book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if not book:
            conn.close()
            self._json(404, {"error": "Book not found"})
            return
        if user["role"] != "admin" and book["seller_id"] != user["id"]:
            conn.close()
            self._json(403, {"error": "Cannot edit another seller's listing"})
            return

        condition = data.get("condition", book["condition"])
        if condition not in VALID_CONDITIONS:
            conn.close()
            self._json(400, {"error": "Invalid book condition"})
            return
        price = float(data.get("price_inr", book["price_inr"]))
        stock = int(data.get("stock_qty", book["stock_qty"]))
        is_available = 1 if (data.get("is_available", book["is_available"]) and stock > 0) else 0

        conn.execute(
            """UPDATE books SET title=?, author=?, price_inr=?, condition=?, listing_type=?, description=?, stock_qty=?, is_available=?, updated_at=datetime('now')
               WHERE id=?""",
            (
                (data.get("title") or book["title"]).strip(),
                (data.get("author") or book["author"]).strip(),
                price,
                condition,
                "new" if condition == "New" else "used",
                (data.get("description") or book["description"]).strip(),
                stock,
                is_available,
                book_id,
            ),
        )
        conn.commit()
        updated = dict(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
        conn.close()
        self._json(200, {"book": updated})

    def _handle_add_cart(self, user: Dict[str, Any], data: Dict[str, Any]) -> None:
        book_id = int(data.get("book_id", 0))
        qty = max(1, int(data.get("quantity", 1)))
        conn = get_db()
        book = conn.execute("SELECT id, stock_qty, is_available FROM books WHERE id = ?", (book_id,)).fetchone()
        if not book or not book["is_available"] or book["stock_qty"] < qty:
            conn.close()
            self._json(400, {"error": "Requested quantity is unavailable"})
            return
        conn.execute(
            """INSERT INTO cart_items (user_id, book_id, quantity) VALUES (?, ?, ?)
               ON CONFLICT(user_id, book_id) DO UPDATE SET quantity = MIN(?, excluded.quantity + cart_items.quantity)""",
            (user["id"], book_id, qty, book["stock_qty"]),
        )
        conn.commit()
        conn.close()
        self._json(200, {"message": "Added to cart"})

    def _handle_toggle_wishlist(self, user: Dict[str, Any], data: Dict[str, Any]) -> None:
        book_id = int(data.get("book_id", 0))
        conn = get_db()
        existing = conn.execute("SELECT id FROM wishlist_items WHERE user_id = ? AND book_id = ?", (user["id"], book_id)).fetchone()
        if existing:
            conn.execute("DELETE FROM wishlist_items WHERE id = ?", (existing["id"],))
            saved = False
        else:
            conn.execute("INSERT INTO wishlist_items (user_id, book_id) VALUES (?, ?)", (user["id"], book_id))
            saved = True
        conn.commit()
        conn.close()
        self._json(200, {"saved": saved})

    def _handle_create_order(self, user: Dict[str, Any], data: Dict[str, Any]) -> None:
        shipping_name = (data.get("shipping_name") or "").strip()
        shipping_phone = (data.get("shipping_phone") or "").strip()
        shipping_address = (data.get("shipping_address") or "").strip()
        shipping_city = (data.get("shipping_city") or "").strip()
        shipping_state = (data.get("shipping_state") or "").strip()
        shipping_pincode = (data.get("shipping_pincode") or "").strip()
        payment_method = data.get("payment_method", "razorpay")

        if not all([shipping_name, shipping_phone, shipping_address, shipping_city, shipping_state]):
            self._json(400, {"error": "Complete shipping address is required"})
            return
        if not PINCODE_RE.match(shipping_pincode):
            self._json(400, {"error": "Valid 6-digit Indian pincode is required"})
            return
        if payment_method not in {"razorpay", "cod"}:
            self._json(400, {"error": "Unsupported payment method"})
            return

        cfg = get_razorpay_config()
        if payment_method == "cod" and not cfg["cod_enabled"]:
            self._json(400, {"error": "Cash on Delivery is currently disabled"})
            return

        conn = get_db()
        cart = conn.execute(
            """SELECT ci.quantity, b.* FROM cart_items ci
               JOIN books b ON b.id = ci.book_id
               WHERE ci.user_id = ?""",
            (user["id"],),
        ).fetchall()
        if not cart:
            conn.close()
            self._json(400, {"error": "Your cart is empty"})
            return

        for item in cart:
            if not item["is_available"] or item["stock_qty"] < item["quantity"]:
                conn.close()
                self._json(409, {"error": f"Insufficient stock for '{item['title']}'"})
                return

        subtotal = sum(float(i["price_inr"]) * int(i["quantity"]) for i in cart)
        shipping_inr = 0.0 if subtotal >= float(os.environ.get("FREE_SHIPPING_THRESHOLD_INR", "499")) else float(os.environ.get("STANDARD_SHIPPING_INR", "49"))
        cod_fee = cfg["cod_fee_inr"] if payment_method == "cod" else 0.0
        total = round(subtotal + shipping_inr + cod_fee, 2)
        order_number = f"PKL-2026-{secrets.randbelow(9000) + 1000}"

        payment_status = "cod_pending" if payment_method == "cod" else "pending"
        order_status = "confirmed" if payment_method == "cod" else "placed"

        conn.execute(
            """INSERT INTO orders (
                order_number, buyer_id, shipping_name, shipping_phone, shipping_address,
                shipping_city, shipping_state, shipping_pincode, subtotal_inr, shipping_inr,
                cod_fee_inr, total_inr, payment_method, payment_status, order_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (order_number, user["id"], shipping_name, shipping_phone, shipping_address, shipping_city, shipping_state, shipping_pincode, subtotal, shipping_inr, cod_fee, total, payment_method, payment_status, order_status),
        )
        order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

        for item in cart:
            conn.execute(
                """INSERT INTO order_items (order_id, book_id, seller_id, title_snapshot, price_inr, quantity, condition_snapshot, item_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, item["id"], item["seller_id"], item["title"], item["price_inr"], item["quantity"], item["condition"], order_status),
            )
            new_stock = item["stock_qty"] - item["quantity"]
            conn.execute(
                "UPDATE books SET stock_qty = ?, is_available = ?, sales_count = sales_count + ? WHERE id = ?",
                (new_stock, 1 if new_stock > 0 else 0, item["quantity"], item["id"]),
            )

        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))

        gateway_payload = None
        if payment_method == "razorpay":
            gateway_payload = create_razorpay_order(total, order_number)
            conn.execute(
                "INSERT INTO payments (order_id, provider, mode, gateway_order_id, amount_inr, currency, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (order_id, "razorpay", gateway_payload["mode"], gateway_payload["gateway_order_id"], total, "INR", "created"),
            )
        else:
            conn.execute(
                "INSERT INTO payments (order_id, provider, mode, amount_inr, currency, status) VALUES (?, ?, ?, ?, ?, ?)",
                (order_id, "cod", "live", total, "INR", "cod_pending"),
            )

        conn.commit()
        order = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        conn.close()
        self._json(201, {"order": order, "razorpay": gateway_payload})

    def _handle_verify_payment(self, user: Dict[str, Any], data: Dict[str, Any]) -> None:
        order_id = int(data.get("order_id", 0))
        gw_order_id = data.get("razorpay_order_id") or ""
        gw_payment_id = data.get("razorpay_payment_id") or f"pay_test_{secrets.token_hex(6)}"
        gw_sig = data.get("razorpay_signature") or ""

        conn = get_db()
        order = conn.execute("SELECT * FROM orders WHERE id = ? AND buyer_id = ?", (order_id, user["id"])).fetchone()
        if not order:
            conn.close()
            self._json(404, {"error": "Order not found"})
            return

        verification = verify_razorpay_signature(gw_order_id, gw_payment_id, gw_sig)
        if not verification["valid"]:
            conn.execute("UPDATE orders SET payment_status = 'failed' WHERE id = ?", (order_id,))
            conn.execute("UPDATE payments SET status = 'failed' WHERE order_id = ?", (order_id,))
            conn.commit()
            conn.close()
            self._json(400, {"error": verification.get("reason", "Payment verification failed")})
            return

        new_pay_status = verification["status"]
        conn.execute("UPDATE orders SET payment_status = ?, order_status = 'confirmed', updated_at = datetime('now') WHERE id = ?", (new_pay_status, order_id))
        conn.execute("UPDATE order_items SET item_status = 'confirmed' WHERE order_id = ?", (order_id,))
        conn.execute(
            "UPDATE payments SET gateway_payment_id = ?, gateway_signature = ?, status = ? WHERE order_id = ?",
            (gw_payment_id, gw_sig, "captured" if verification["mode"] == "live" else "authorized", order_id),
        )
        conn.commit()
        conn.close()
        self._json(200, {"verified": True, "payment_status": new_pay_status, "mode": verification["mode"], "notice": verification.get("notice")})

    def _handle_admin_overview(self) -> None:
        conn = get_db()
        users = [dict(r) for r in conn.execute("SELECT id, name, email, role, city, state, is_active, created_at FROM users ORDER BY created_at DESC").fetchall()]
        books = [dict(r) for r in conn.execute("SELECT b.*, u.name AS seller_name, c.name AS category_name FROM books b JOIN users u ON u.id = b.seller_id JOIN categories c ON c.id = b.category_id ORDER BY b.created_at DESC").fetchall()]
        orders = [dict(r) for r in conn.execute("SELECT o.*, u.name AS buyer_name FROM orders o JOIN users u ON u.id = o.buyer_id ORDER BY o.created_at DESC").fetchall()]
        payments = [dict(r) for r in conn.execute("SELECT * FROM payments ORDER BY created_at DESC").fetchall()]
        category_stats = [dict(r) for r in conn.execute(
            """SELECT c.name, COUNT(b.id) AS listings, COALESCE(SUM(b.sales_count), 0) AS units_sold
               FROM categories c LEFT JOIN books b ON b.category_id = c.id GROUP BY c.id"""
        ).fetchall()]
        conn.close()
        self._json(200, {
            "users": users,
            "books": books,
            "orders": orders,
            "payments": payments,
            "reports": {"by_category": category_stats},
        })


def run_server() -> None:
    init_and_seed(DB_PATH)
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), MarketplaceHandler)
    print(f"Pustakalaya server running on http://localhost:{port}")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
