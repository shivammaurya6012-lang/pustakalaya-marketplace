# Pustakalaya — Online Book Marketplace Architecture & Database Schema

## 1. System Architecture Overview

Pustakalaya is a full-stack online book marketplace supporting **New Books**, **Second-Hand Books**, and **Peer-to-Peer Used Book Selling** across India (INR `₹` pricing, Indian pincode/address support, Razorpay payment gateway integration with Test Mode + Cash on Delivery).

### Layers
1. **Frontend (Responsive SPA — `frontend/index.html`)**
   - Built with semantic HTML5, Tailwind CSS, and modular vanilla JavaScript (state-driven reactive rendering).
   - **Design System**: Warm Cream background (`#FAF6F0`), Card Surface (`#FFFFFF` / `#F3ECE1`), Dark Navy primary text & headers (`#14213D`), Burnt Orange primary accent (`#E85D26`), Forest Green success (`#1F7A5A`), Amber warning (`#D97706`).
   - **Views**:
     - Homepage (Hero, Search Bar, Categories, Featured Books, Bestsellers, Recently Listed Used Books, How It Works)
     - Catalog / Browse (Live Search, Category, Condition, Price Range, Availability, Seller Type filters, Sorting)
     - Book Detail Page (Cover, Title, Author, ISBN-13, Category, Condition Badge, Price/MRP, Description, Seller Profile Card, Stock/Availability, Add to Cart, Wishlist, Related Books)
     - Shopping Cart & Wishlist Drawers/Pages
     - Checkout & Order Tracking (Shipping Address, Payment Method: Razorpay Test Mode / Cash on Delivery, Order Confirmation, Live Order Status Timeline)
     - Auth (Register, Login, Role-based Session) & User Profile (Buyer & Seller Profile, Bio, Location, Seller Rating)
     - Seller Dashboard (Create/Edit/Remove Listings, Manage Incoming Orders & Update Fulfillment Status)
     - Admin Dashboard (Manage Users, Books, Orders, Categories, Payments, & Analytics Reports)

2. **Backend API (`backend/server.py` — Python 3.11 HTTP Server + SQLite3)**
   - Zero-external-dependency RESTful JSON API (`http.server` + `sqlite3` + `hmac`/`hashlib`/`secrets`) so it runs out of the box in any Python 3.10+ environment.
   - **Security & Auth**:
     - Passwords hashed with PBKDF2-HMAC-SHA256 (100,000 iterations + per-user 16-byte salt).
     - Stateless HMAC-SHA256 signed JWT-style bearer tokens (`Authorization: Bearer <token>`) with expiration.
     - Role-Based Access Control (`buyer`, `seller`, `admin`) enforced on protected endpoints.
     - Server-side input validation (email format, ISBN-10/13, price > 0, valid condition enum, stock >= 0, state transition checks).
     - Secrets (`JWT_SECRET`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) loaded strictly from environment variables—never exposed to frontend code.

3. **Payment Integration (Razorpay — India)**
   - **Live Mode**: When `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` are configured in `.env`, the backend creates a real Razorpay Order via `https://api.razorpay.com/v1/orders` and verifies payment signatures using `HMAC-SHA256(razorpay_order_id + "|" + razorpay_payment_id, RAZORPAY_KEY_SECRET)`.
   - **Test Mode**: When credentials are not configured, the backend operates in explicit `test_mode: true`, returning a clearly marked test order (`order_test_...`) and requiring explicit test-mode verification—never silently faking a live payment.
   - **Cash on Delivery (COD)**: Configurable via `ENABLE_COD=true` (with optional COD fee/limit validation).

---

## 2. Database Schema (SQLite / PostgreSQL-compatible)

### Tables
1. `users` — `id`, `name`, `email` (unique), `password_hash`, `role` (`buyer` | `seller` | `admin`), `phone`, `city`, `state`, `pincode`, `bio`, `is_active`, `created_at`
2. `categories` — `id`, `name`, `slug` (unique), `description`, `icon`, `created_at`
3. `books` — `id`, `seller_id` (FK -> `users.id`), `category_id` (FK -> `categories.id`), `title`, `author`, `isbn`, `price_inr`, `original_mrp_inr`, `condition` (`New` | `Like New` | `Very Good` | `Good` | `Acceptable`), `listing_type` (`new` | `used`), `description`, `image_url`, `stock_qty`, `is_available`, `is_featured`, `is_bestseller`, `sales_count`, `created_at`, `updated_at`
4. `wishlist_items` — `id`, `user_id` (FK), `book_id` (FK), `created_at` (unique `(user_id, book_id)`)
5. `cart_items` — `id`, `user_id` (FK), `book_id` (FK), `quantity`, `created_at` (unique `(user_id, book_id)`)
6. `orders` — `id`, `order_number` (unique), `buyer_id` (FK -> `users.id`), `shipping_name`, `shipping_phone`, `shipping_address`, `shipping_city`, `shipping_state`, `shipping_pincode`, `subtotal_inr`, `shipping_inr`, `cod_fee_inr`, `total_inr`, `payment_method` (`razorpay` | `cod`), `payment_status` (`pending` | `test_verified` | `paid` | `failed` | `cod_pending` | `refunded`), `order_status` (`placed` | `confirmed` | `packed` | `shipped` | `delivered` | `cancelled`), `created_at`, `updated_at`
7. `order_items` — `id`, `order_id` (FK -> `orders.id`), `book_id` (FK -> `books.id`), `seller_id` (FK -> `users.id`), `title_snapshot`, `price_inr`, `quantity`, `condition_snapshot`, `item_status` (`placed` | `confirmed` | `shipped` | `delivered` | `cancelled`)
8. `payments` — `id`, `order_id` (FK -> `orders.id`), `provider` (`razorpay` | `cod`), `mode` (`live` | `test`), `gateway_order_id`, `gateway_payment_id`, `gateway_signature`, `amount_inr`, `currency` (`INR`), `status` (`created` | `authorized` | `captured` | `failed` | `cod_pending`), `raw_payload`, `created_at`
