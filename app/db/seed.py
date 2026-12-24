"""Realistic e-commerce & logistics SQLite sample database seeder."""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app.config import DEFAULT_DB_PATH

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS cities (
    city_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    region TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT 'Turkey',
    hub_tier TEXT NOT NULL CHECK (hub_tier IN ('Primary', 'Secondary', 'Remote')),
    avg_transit_days INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    segment TEXT NOT NULL CHECK (segment IN ('Consumer', 'SMB', 'Enterprise')),
    city_id INTEGER NOT NULL,
    signup_date TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (city_id) REFERENCES cities(city_id)
);

CREATE TABLE IF NOT EXISTS products (
    product_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL,
    unit_cost REAL NOT NULL,
    stock_qty INTEGER NOT NULL,
    weight_kg REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('delivered', 'shipped', 'processing', 'delayed', 'cancelled')),
    payment_method TEXT NOT NULL CHECK (payment_method IN ('credit_card', 'bank_transfer', 'cash_on_delivery', 'wallet')),
    total_amount REAL NOT NULL,
    cancel_reason TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    discount_pct REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id)
);

CREATE TABLE IF NOT EXISTS shipments (
    shipment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    origin_city_id INTEGER NOT NULL,
    destination_city_id INTEGER NOT NULL,
    carrier TEXT NOT NULL,
    shipped_at TEXT,
    estimated_delivery TEXT,
    delivered_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('in_transit', 'delivered', 'delayed', 'returned', 'pending')),
    delay_days INTEGER NOT NULL DEFAULT 0,
    delay_reason TEXT,
    shipping_cost REAL NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (origin_city_id) REFERENCES cities(city_id),
    FOREIGN KEY (destination_city_id) REFERENCES cities(city_id)
);

CREATE INDEX IF NOT EXISTS idx_customers_city ON customers(city_id);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(order_date);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_order_items_product ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_shipments_order ON shipments(order_id);
CREATE INDEX IF NOT EXISTS idx_shipments_status ON shipments(status);
"""

CITIES = [
    ("Istanbul", "Marmara", "Turkey", "Primary", 1),
    ("Ankara", "Central Anatolia", "Turkey", "Primary", 2),
    ("Izmir", "Aegean", "Turkey", "Primary", 2),
    ("Bursa", "Marmara", "Turkey", "Secondary", 2),
    ("Antalya", "Mediterranean", "Turkey", "Secondary", 3),
    ("Adana", "Mediterranean", "Turkey", "Secondary", 3),
    ("Konya", "Central Anatolia", "Turkey", "Secondary", 3),
    ("Gaziantep", "Southeastern", "Turkey", "Secondary", 4),
    ("Kayseri", "Central Anatolia", "Turkey", "Secondary", 3),
    ("Trabzon", "Black Sea", "Turkey", "Remote", 4),
    ("Samsun", "Black Sea", "Turkey", "Secondary", 3),
    ("Diyarbakir", "Southeastern", "Turkey", "Remote", 5),
    ("Erzurum", "Eastern Anatolia", "Turkey", "Remote", 5),
    ("Eskisehir", "Central Anatolia", "Turkey", "Secondary", 2),
    ("Mersin", "Mediterranean", "Turkey", "Secondary", 3),
    ("Van", "Eastern Anatolia", "Turkey", "Remote", 6),
]

FIRST_NAMES = [
    "Ahmet", "Mehmet", "Ayse", "Fatma", "Emre", "Zeynep", "Can", "Elif",
    "Burak", "Merve", "Deniz", "Selin", "Kerem", "Ece", "Murat", "Irem",
    "Omer", "Yagmur", "Kaan", "Derya", "Sinan", "Gizem", "Tarik", "Melis",
    "Liam", "Emma", "Noah", "Olivia", "Lucas", "Sophia",
]

LAST_NAMES = [
    "Yilmaz", "Kaya", "Demir", "Sahin", "Celik", "Yildiz", "Aydin", "Ozturk",
    "Arslan", "Dogan", "Kilic", "Aslan", "Cetin", "Kara", "Koc", "Kurt",
    "Ozkan", "Simsek", "Polat", "Acar", "Erdoğan", "Tekin", "Bulut", "Aksoy",
]

PRODUCT_CATALOG = [
    ("EL-1001", "Wireless Noise-Canceling Headphones", "Electronics", 149.90, 82.00, 0.35),
    ("EL-1002", "USB-C 7-in-1 Hub", "Electronics", 44.50, 19.00, 0.18),
    ("EL-1003", "Mechanical Keyboard TKL", "Electronics", 89.00, 44.00, 0.95),
    ("EL-1004", "4K Webcam Pro", "Electronics", 119.00, 61.00, 0.30),
    ("EL-1005", "Portable SSD 1TB", "Electronics", 99.90, 58.00, 0.12),
    ("EL-1006", "Smart Desk Lamp LED", "Electronics", 54.00, 24.50, 0.85),
    ("HM-2001", "Ceramic Pour-Over Coffee Set", "Home & Kitchen", 39.90, 16.00, 1.10),
    ("HM-2002", "Stainless Insulated Thermos 1L", "Home & Kitchen", 32.00, 12.50, 0.55),
    ("HM-2003", "Air Purifier Compact", "Home & Kitchen", 165.00, 92.00, 3.40),
    ("HM-2004", "Ergonomic Memory Foam Pillow", "Home & Kitchen", 49.00, 20.00, 1.25),
    ("HM-2005", "Cast Iron Skillet 28cm", "Home & Kitchen", 64.90, 29.00, 2.80),
    ("OF-3001", "Adjustable Laptop Stand", "Office", 42.00, 17.50, 0.90),
    ("OF-3002", "Mesh Ergonomic Office Chair", "Office", 249.00, 138.00, 14.50),
    ("OF-3003", "Leather Desk Mat XL", "Office", 29.90, 11.00, 0.65),
    ("OF-3004", "Monitor Arm Single Gas Spring", "Office", 74.00, 36.00, 3.20),
    ("OF-3005", "Noise-Absorbing Desk Divider", "Office", 59.00, 27.00, 2.40),
    ("SP-4001", "Resistance Bands Set", "Sports & Outdoor", 24.90, 8.20, 0.45),
    ("SP-4002", "Insulated Trail Backpack 25L", "Sports & Outdoor", 84.00, 39.00, 1.15),
    ("SP-4003", "Folding Camping Chair", "Sports & Outdoor", 52.00, 23.00, 2.30),
    ("SP-4004", "Smart Jump Rope", "Sports & Outdoor", 29.50, 11.80, 0.30),
    ("LG-5001", "Heavy-Duty Packing Tape (6-Pack)", "Logistics Supplies", 18.90, 7.50, 1.00),
    ("LG-5002", "Thermal Shipping Label Printer", "Logistics Supplies", 139.00, 76.00, 1.60),
    ("LG-5003", "Corrugated Mailer Boxes (50-Pack)", "Logistics Supplies", 46.00, 21.00, 6.20),
    ("LG-5004", "Digital Parcel Scale 30kg", "Logistics Supplies", 58.00, 28.00, 2.10),
    ("LG-5005", "Bubble Wrap Roll 50m", "Logistics Supplies", 27.50, 12.00, 1.90),
    ("AP-6001", "Waterproof Commuter Jacket", "Apparel", 112.00, 52.00, 0.70),
    ("AP-6002", "Merino Wool Crew Socks (3-Pack)", "Apparel", 22.00, 8.40, 0.22),
    ("AP-6003", "Canvas Messenger Bag", "Apparel", 68.00, 31.00, 0.85),
    ("AC-7001", "Travel Cable Organizer Pouch", "Accessories", 21.90, 7.90, 0.25),
    ("AC-7002", "RFID Blocking Slim Wallet", "Accessories", 34.00, 12.80, 0.10),
]

CARRIERS = ["EchoExpress", "AnatoliaCargo", "MarmaraPost", "SwiftShip", "NordicLine"]
CANCEL_REASONS = [
    "Customer changed mind",
    "Payment verification failed",
    "Out of stock at nearest hub",
    "Duplicate order",
    "Delivery ETA too long",
]
DELAY_REASONS = [
    "Severe weather disruption",
    "Regional hub backlog",
    "Incorrect recipient address",
    "Vehicle maintenance delay",
    "High seasonal volume",
]
PAYMENT_METHODS = ["credit_card", "bank_transfer", "cash_on_delivery", "wallet"]
SEGMENTS = ["Consumer", "SMB", "Enterprise"]


def seed_database(db_path: Path = DEFAULT_DB_PATH, force: bool = False) -> dict[str, int]:
    """Create and seed the sample SQLite database if it does not already exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and not force:
        return {}

    if db_path.exists() and force:
        db_path.unlink()

    rng = random.Random(42)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)
        cur = conn.cursor()

        # 1. Cities (16 rows)
        cur.executemany(
            """
            INSERT INTO cities (name, region, country, hub_tier, avg_transit_days)
            VALUES (?, ?, ?, ?, ?)
            """,
            CITIES,
        )

        # Lookup city metadata by 1-based city_id
        city_transit = {idx + 1: row[4] for idx, row in enumerate(CITIES)}
        origin_hubs = [1, 2, 3]  # Istanbul, Ankara, Izmir

        # 2. Products (30 rows)
        products_rows = [
            (sku, name, category, price, cost, rng.randint(15, 450), weight)
            for sku, name, category, price, cost, weight in PRODUCT_CATALOG
        ]
        cur.executemany(
            """
            INSERT INTO products (sku, name, category, unit_price, unit_cost, stock_qty, weight_kg)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            products_rows,
        )

        # 3. Customers (260 rows)
        base_date = datetime(2025, 1, 1)
        customer_cities: dict[int, int] = {}
        customers_rows = []
        used_emails: set[str] = set()
        for i in range(1, 261):
            first = rng.choice(FIRST_NAMES)
            last = rng.choice(LAST_NAMES)
            email_base = f"{first.lower()}.{last.lower()}{i}@example.com"
            while email_base in used_emails:
                email_base = f"{first.lower()}.{last.lower()}{i}_{rng.randint(10,99)}@example.com"
            used_emails.add(email_base)
            # Weight customers toward primary/secondary cities
            city_id = rng.choices(
                population=list(range(1, len(CITIES) + 1)),
                weights=[22, 14, 13, 8, 7, 5, 5, 4, 4, 3, 4, 3, 2, 4, 3, 2],
                k=1,
            )[0]
            customer_cities[i] = city_id
            segment = rng.choices(SEGMENTS, weights=[65, 25, 10], k=1)[0]
            signup = (base_date + timedelta(days=rng.randint(0, 520))).strftime("%Y-%m-%d")
            is_active = 0 if rng.random() < 0.08 else 1
            customers_rows.append((f"{first} {last}", email_base, segment, city_id, signup, is_active))

        cur.executemany(
            """
            INSERT INTO customers (full_name, email, segment, city_id, signup_date, is_active)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            customers_rows,
        )

        # 4. Orders (900 rows), Order Items (~2,200+ rows), Shipments (~800+ rows)
        orders_start = datetime(2025, 6, 1)
        order_rows = []
        item_rows = []
        shipment_rows = []

        for order_id in range(1, 901):
            customer_id = rng.randint(1, 260)
            order_dt = orders_start + timedelta(
                days=rng.randint(0, 540),
                hours=rng.randint(8, 22),
                minutes=rng.randint(0, 59),
            )
            status = rng.choices(
                population=["delivered", "shipped", "processing", "delayed", "cancelled"],
                weights=[58, 12, 7, 13, 10],
                k=1,
            )[0]
            payment = rng.choices(PAYMENT_METHODS, weights=[58, 16, 12, 14], k=1)[0]
            cancel_reason = rng.choice(CANCEL_REASONS) if status == "cancelled" else None

            num_items = rng.choices([1, 2, 3, 4], weights=[35, 35, 20, 10], k=1)[0]
            picked_products = rng.sample(range(1, len(PRODUCT_CATALOG) + 1), k=num_items)
            order_total = 0.0
            total_weight = 0.0

            for prod_id in picked_products:
                unit_price = PRODUCT_CATALOG[prod_id - 1][3]
                weight = PRODUCT_CATALOG[prod_id - 1][5]
                qty = rng.choices([1, 2, 3, 5], weights=[55, 25, 13, 7], k=1)[0]
                discount_pct = rng.choices([0, 5, 10, 15, 20], weights=[55, 15, 15, 10, 5], k=1)[0]
                line_total = round(unit_price * qty * (1 - discount_pct / 100.0), 2)
                order_total += line_total
                total_weight += weight * qty
                item_rows.append((order_id, prod_id, qty, unit_price, discount_pct, line_total))

            order_total = round(order_total, 2)
            order_rows.append(
                (
                    customer_id,
                    order_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    status,
                    payment,
                    order_total,
                    cancel_reason,
                )
            )

            # Create shipments for non-cancelled orders (and some cancelled-in-return cases)
            if status != "cancelled" or rng.random() < 0.2:
                origin_id = rng.choice(origin_hubs)
                dest_id = customer_cities[customer_id]
                carrier = rng.choice(CARRIERS)
                base_transit = city_transit[dest_id]
                shipped_dt = order_dt + timedelta(hours=rng.randint(6, 36))
                est_dt = shipped_dt + timedelta(days=base_transit)
                shipping_cost = round(6.50 + total_weight * 1.45 + base_transit * 1.15, 2)

                ship_status = "pending"
                shipped_str: str | None = None
                est_str: str | None = est_dt.strftime("%Y-%m-%d %H:%M:%S")
                delivered_str: str | None = None
                delay_days = 0
                delay_reason: str | None = None

                if status == "delivered":
                    ship_status = "delivered"
                    shipped_str = shipped_dt.strftime("%Y-%m-%d %H:%M:%S")
                    # Small share of delivered orders still arrived late
                    if rng.random() < 0.16:
                        delay_days = rng.randint(1, 4)
                        delay_reason = rng.choice(DELAY_REASONS)
                    delivered_dt = est_dt + timedelta(days=delay_days, hours=rng.randint(-4, 8))
                    delivered_str = delivered_dt.strftime("%Y-%m-%d %H:%M:%S")
                elif status == "delayed":
                    ship_status = "delayed"
                    shipped_str = shipped_dt.strftime("%Y-%m-%d %H:%M:%S")
                    delay_days = rng.randint(2, 9)
                    delay_reason = rng.choice(DELAY_REASONS)
                elif status == "shipped":
                    ship_status = "in_transit"
                    shipped_str = shipped_dt.strftime("%Y-%m-%d %H:%M:%S")
                elif status == "cancelled":
                    ship_status = "returned"
                    shipped_str = shipped_dt.strftime("%Y-%m-%d %H:%M:%S")
                    delay_days = rng.randint(0, 2)
                    delay_reason = "Order cancelled after dispatch"
                else:  # processing
                    ship_status = "pending"
                    est_str = None

                shipment_rows.append(
                    (
                        order_id,
                        origin_id,
                        dest_id,
                        carrier,
                        shipped_str,
                        est_str,
                        delivered_str,
                        ship_status,
                        delay_days,
                        delay_reason,
                        shipping_cost,
                    )
                )

        cur.executemany(
            """
            INSERT INTO orders (customer_id, order_date, status, payment_method, total_amount, cancel_reason)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            order_rows,
        )
        cur.executemany(
            """
            INSERT INTO order_items (order_id, product_id, quantity, unit_price, discount_pct, line_total)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            item_rows,
        )
        cur.executemany(
            """
            INSERT INTO shipments (
                order_id, origin_city_id, destination_city_id, carrier,
                shipped_at, estimated_delivery, delivered_at,
                status, delay_days, delay_reason, shipping_cost
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            shipment_rows,
        )

        conn.commit()
        return {
            "cities": len(CITIES),
            "products": len(products_rows),
            "customers": len(customers_rows),
            "orders": len(order_rows),
            "order_items": len(item_rows),
            "shipments": len(shipment_rows),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    counts = seed_database(force=True)
    total = sum(counts.values())
    print(f"Seeded {DEFAULT_DB_PATH} with {total} total rows: {counts}")
