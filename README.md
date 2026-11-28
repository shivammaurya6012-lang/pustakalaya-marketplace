# Pustakalaya — Full-Stack Online Book Marketplace

A modern, responsive online book marketplace for **new books**, **second-hand books**, and **peer-to-peer used book selling** in India, featuring a warm cream (`#FAF6F0`), dark navy (`#14213D`), and burnt orange (`#E85D26`) editorial design.

## Features
- **Marketplace & Discovery**: Hero section, live search, category browsing, Featured Books, Bestsellers, Recently Listed Used Books, and How It Works.
- **Conditions Supported**: `New`, `Like New`, `Very Good`, `Good`, and `Acceptable`.
- **Full-Stack Persistence**: SQLite database (`backend/schema.sql`) with realistic Indian & international sample catalog (`backend/seed.py`).
- **Authentication & RBAC**: PBKDF2-HMAC-SHA256 password hashing, HMAC-SHA256 signed bearer tokens, Buyer, Seller, and Admin roles.
- **Payments (India)**: Razorpay Order creation & HMAC-SHA256 signature verification (runs in explicit **Test Mode** when `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` are unset) + **Cash on Delivery (COD)**.
- **Dashboards**: Buyer Profile & Order Tracking, Seller Dashboard (create/edit/delete listings, update order status), and Admin Dashboard (manage users, books, orders, categories, payments, and reports).

## Quick Start (Local Backend + Frontend)
1. **Configure Environment**:
   ```bash
   cp .env.example .env
   # Set JWT_SECRET and (optionally) RAZORPAY_KEY_ID & RAZORPAY_KEY_SECRET
   ```
2. **Run the Server** (Python 3.10+ required, zero external pip packages needed):
   ```bash
   python3 backend/server.py
   ```
3. **Open in Browser**:
   Visit `http://localhost:8000`

## Demo Accounts (Seeded Automatically)
| Role | Email | Password |
| :--- | :--- | :--- |
| Admin | `admin@pustakalaya.in` | `Admin@123` |
| Seller | `meera.books@pustakalaya.in` | `Seller@123` |
| Seller | `rohan.reads@pustakalaya.in` | `Seller@123` |
| Buyer | `ananya@pustakalaya.in` | `Buyer@123` |

## What Remains for Production Deployment
- Set a strong 64-character `JWT_SECRET` in `.env`.
- Add your live or test `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` from the Razorpay Dashboard.
- Place behind a reverse proxy (Nginx/Caddy) with HTTPS and migrate `schema.sql` to PostgreSQL if scaling beyond single-node SQLite.
