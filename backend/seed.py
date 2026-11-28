import sqlite3
from pathlib import Path
from auth import hash_password


def init_and_seed(db_path: str) -> None:
    schema_path = Path(__file__).parent / "schema.sql"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    with open(schema_path, "r", encoding="utf-8") as f:
        conn.executescript(f.read())

    # Skip seeding if users already exist
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count > 0:
        conn.close()
        return

    users = [
        ("Aarav Sharma", "admin@pustakalaya.in", hash_password("Admin@123"), "admin", "+91 98100 11223", "New Delhi", "Delhi", "110001", "Marketplace Administrator"),
        ("Meera Nair", "meera.books@pustakalaya.in", hash_password("Seller@123"), "seller", "+91 98201 44556", "Bengaluru", "Karnataka", "560001", "Independent bookseller & rare edition curator in Indiranagar."),
        ("Rohan Kulkarni", "rohan.reads@pustakalaya.in", hash_password("Seller@123"), "seller", "+91 97654 33210", "Pune", "Maharashtra", "411004", "Engineering grad selling well-kept tech, sci-fi, and UPSC books."),
        ("Ananya Verma", "ananya@pustakalaya.in", hash_password("Buyer@123"), "buyer", "+91 98390 77889", "Agra", "Uttar Pradesh", "282001", "Avid reader of Indian fiction and history."),
    ]
    conn.executemany(
        "INSERT INTO users (name, email, password_hash, role, phone, city, state, pincode, bio) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        users,
    )

    categories = [
        ("Fiction & Literature", "fiction-literature", "Contemporary novels, literary classics, and Indian fiction", "book-open"),
        ("Technology & Coding", "technology-coding", "Software engineering, AI, algorithms, and system design", "cpu"),
        ("Business & Finance", "business-finance", "Startups, investing, economics, and leadership", "briefcase"),
        ("Academic & Exam Prep", "academic-exam-prep", "NCERT, GATE, UPSC, JEE, and university textbooks", "graduation-cap"),
        ("Self-Help & Mindfulness", "self-help-mindfulness", "Habits, productivity, psychology, and philosophy", "sparkles"),
        ("History & Biography", "history-biography", "Indian heritage, world history, and memoirs", "landmark"),
    ]
    conn.executemany(
        "INSERT INTO categories (name, slug, description, icon) VALUES (?, ?, ?, ?)",
        categories,
    )

    # Fetch IDs
    seller_meera = conn.execute("SELECT id FROM users WHERE email = 'meera.books@pustakalaya.in'").fetchone()[0]
    seller_rohan = conn.execute("SELECT id FROM users WHERE email = 'rohan.reads@pustakalaya.in'").fetchone()[0]
    buyer_ananya = conn.execute("SELECT id FROM users WHERE email = 'ananya@pustakalaya.in'").fetchone()[0]

    cats = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM categories").fetchall()}

    books = [
        (seller_meera, cats["fiction-literature"], "The Palace of Illusions", "Chitra Banerjee Divakaruni", "9780330458535", 349, 499, "New", "new", "A luminous retelling of the Mahabharata through Panchaali's eyes. Brand new paperback edition.", "", 18, 1, 1, 1, 142),
        (seller_meera, cats["self-help-mindfulness"], "Atomic Habits", "James Clear", "9781847941831", 449, 799, "New", "new", "An easy and proven way to build good habits and break bad ones. International paperback edition.", "", 25, 1, 1, 1, 310),
        (seller_meera, cats["business-finance"], "The Psychology of Money", "Morgan Housel", "9789390166268", 299, 399, "New", "new", "Timeless lessons on wealth, greed, and happiness. Indian paperback edition.", "", 30, 1, 1, 1, 275),
        (seller_rohan, cats["technology-coding"], "Designing Data-Intensive Applications", "Martin Kleppmann", "9781449373320", 1150, 2250, "Like New", "used", "Read once for system design prep. Clean pages, zero highlights, crisp spine.", "", 1, 1, 1, 0, 18),
        (seller_rohan, cats["academic-exam-prep"], "Indian Polity (7th Edition)", "M. Laxmikanth", "9789355325341", 520, 895, "Very Good", "used", "Minimal pencil underlining in first 3 chapters; bindings and cover intact.", "", 2, 1, 0, 1, 64),
        (seller_rohan, cats["technology-coding"], "Clean Code: A Handbook of Agile Software Craftsmanship", "Robert C. Martin", "9780132350884", 680, 1499, "Good", "used", "Light shelf wear on corners, all pages crisp and legible. Great for Java/OOP devs.", "", 1, 1, 0, 0, 12),
        (seller_meera, cats["history-biography"], "India After Gandhi", "Ramachandra Guha", "9789382616979", 649, 899, "New", "new", "Revised 10th anniversary edition covering the history of the world's largest democracy.", "", 12, 1, 1, 1, 115),
        (seller_rohan, cats["fiction-literature"], "The God of Small Things", "Arundhati Roy", "9780143028574", 190, 399, "Acceptable", "used", "Well-loved reading copy with creased spine and slight page tanning. Complete and readable.", "", 1, 1, 0, 0, 9),
        (seller_meera, cats["fiction-literature"], "Tomb of Sand", "Geetanjali Shree", "9780143455134", 499, 699, "New", "new", "International Booker Prize winning novel translated from Hindi by Daisy Rockwell.", "", 9, 1, 1, 0, 54),
        (seller_rohan, cats["business-finance"], "Zero to One", "Peter Thiel", "9780753555194", 240, 599, "Like New", "used", "Gift copy, unread condition with spotless cover.", "", 1, 1, 0, 0, 21),
    ]
    conn.executemany(
        """INSERT INTO books (
            seller_id, category_id, title, author, isbn, price_inr, original_mrp_inr,
            condition, listing_type, description, image_url, stock_qty, is_available,
            is_featured, is_bestseller, sales_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        books,
    )

    # Seed one sample completed order so Order Tracking & Admin Reports have realistic initial data
    first_book = conn.execute("SELECT id, seller_id, title, price_inr, condition FROM books WHERE title = 'The Palace of Illusions'").fetchone()
    conn.execute(
        """INSERT INTO orders (
            order_number, buyer_id, shipping_name, shipping_phone, shipping_address,
            shipping_city, shipping_state, shipping_pincode, subtotal_inr, shipping_inr,
            cod_fee_inr, total_inr, payment_method, payment_status, order_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "PKL-2026-1001", buyer_ananya, "Ananya Verma", "+91 98390 77889",
            "42 Civil Lines, Near St. Peter's College", "Agra", "Uttar Pradesh", "282001",
            349, 49, 0, 398, "razorpay", "test_verified", "shipped",
        ),
    )
    order_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        """INSERT INTO order_items (order_id, book_id, seller_id, title_snapshot, price_inr, quantity, condition_snapshot, item_status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (order_id, first_book["id"], first_book["seller_id"], first_book["title"], first_book["price_inr"], 1, first_book["condition"], "shipped"),
    )
    conn.execute(
        """INSERT INTO payments (order_id, provider, mode, gateway_order_id, gateway_payment_id, amount_inr, currency, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (order_id, "razorpay", "test", "order_test_seed1001", "pay_test_seed1001", 398, "INR", "authorized"),
    )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    db_file = str(Path(__file__).parent / "pustakalaya.db")
    init_and_seed(db_file)
    print(f"Seeded database at {db_file}")
