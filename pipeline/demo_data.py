"""
DataPulse — Demo Dataset Generator
Creates a realistic e-commerce dataset with intentional quality issues
for the pipeline to detect and clean.
"""

import random
from datetime import datetime, timedelta
from faker import Faker
import pandas as pd
from database import get_session, DataSource

fake = Faker()
Faker.seed(42)
random.seed(42)

CATEGORIES = {
    "Electronics": ["Smartphone", "Laptop", "Tablet", "Headphones", "Smartwatch", "Camera", "Speaker", "Monitor"],
    "Clothing": ["T-Shirt", "Jeans", "Jacket", "Sneakers", "Dress", "Hoodie", "Shorts", "Boots"],
    "Home": ["Lamp", "Pillow", "Rug", "Blender", "Coffee Maker", "Vacuum", "Chair", "Shelf"],
    "Books": ["Novel", "Textbook", "Cookbook", "Biography", "Manual", "Guide", "Comics", "Journal"],
    "Sports": ["Yoga Mat", "Dumbbells", "Running Shoes", "Bike Helmet", "Tennis Racket", "Ball", "Gloves", "Goggles"],
}

CITIES_BR = [
    ("São Paulo", "SP"), ("Rio de Janeiro", "RJ"), ("Belo Horizonte", "MG"),
    ("Curitiba", "PR"), ("Porto Alegre", "RS"), ("Salvador", "BA"),
    ("Brasília", "DF"), ("Recife", "PE"), ("Fortaleza", "CE"), ("Manaus", "AM"),
]

TIERS = ["standard", "premium", "vip", "enterprise"]
PAYMENT_METHODS = ["credit_card", "debit_card", "pix", "boleto", "wallet"]
ORDER_STATUSES = ["delivered", "shipped", "processing", "cancelled", "returned"]
PAYMENT_STATUSES = ["approved", "pending", "declined", "refunded"]


def generate_products(n=500):
    """Generate product catalog with some quality issues."""
    products = []
    for i in range(1, n + 1):
        cat = random.choice(list(CATEGORIES.keys()))
        subcat = random.choice(CATEGORIES[cat])
        price = round(random.uniform(9.99, 2999.99), 2)
        # Intentional issues: ~3% negative cost, ~1% null name
        cost = round(price * random.uniform(0.2, 0.7), 2)
        if random.random() < 0.03:
            cost = -cost  # quality issue

        name = f"{subcat} {fake.word().capitalize()} {random.choice(['Pro', 'Plus', 'Max', 'Lite', 'X', ''])}"
        if random.random() < 0.01:
            name = None  # quality issue

        products.append({
            "product_id": f"PROD-{i:05d}",
            "name": name,
            "category": cat,
            "subcategory": subcat,
            "price": price,
            "cost": cost,
            "stock": random.randint(0, 500),
            "supplier": fake.company(),
            "created_at": fake.date_time_between(start_date="-2y", end_date="-30d").isoformat(),
        })
    return pd.DataFrame(products)


def generate_customers(n=2000):
    """Generate customer list with some quality issues."""
    customers = []
    for i in range(1, n + 1):
        city, state = random.choice(CITIES_BR)
        email = fake.email()
        # Intentional issues: ~5% invalid email
        if random.random() < 0.05:
            email = random.choice(["invalid-email", "no_at_sign.com", "@missing.com", "   ", fake.word()])

        phone = fake.phone_number()
        # ~2% null phone
        if random.random() < 0.02:
            phone = None

        customers.append({
            "customer_id": f"CUST-{i:05d}",
            "name": fake.name(),
            "email": email,
            "phone": phone,
            "city": city,
            "state": state,
            "country": "Brazil",
            "signup_date": fake.date_time_between(start_date="-3y", end_date="-1d").isoformat(),
            "tier": random.choice(TIERS),
        })

    # Intentional issue: ~2% duplicate customers
    for _ in range(int(n * 0.02)):
        customers.append(random.choice(customers).copy())

    random.shuffle(customers)
    return pd.DataFrame(customers)


def generate_orders(n=10000, n_customers=2000, n_products=500):
    """Generate order data with some quality issues."""
    orders = []
    base_date = datetime.now() - timedelta(days=365)

    for i in range(1, n + 1):
        cust_id = f"CUST-{random.randint(1, n_customers):05d}"
        prod_id = f"PROD-{random.randint(1, n_products):05d}"
        quantity = random.randint(1, 5)
        # Intentional issue: ~0.5% extreme quantity
        if random.random() < 0.005:
            quantity = random.randint(9000, 99999)

        unit_price = round(random.uniform(9.99, 2999.99), 2)
        # ~2% negative price
        if random.random() < 0.02:
            unit_price = -unit_price

        total = round(unit_price * quantity, 2)
        order_date = fake.date_time_between(start_date=base_date, end_date="now")
        ship_days = random.randint(1, 15)

        # ~1% bad date format
        od_str = order_date.isoformat()
        if random.random() < 0.01:
            od_str = order_date.strftime("%d/%m/%Y")

        orders.append({
            "order_id": f"ORD-{i:06d}",
            "customer_id": cust_id,
            "product_id": prod_id,
            "quantity": quantity,
            "unit_price": unit_price,
            "total": total,
            "status": random.choice(ORDER_STATUSES),
            "order_date": od_str,
            "shipping_date": (order_date + timedelta(days=ship_days)).isoformat(),
        })

    # ~2% duplicate orders
    for _ in range(int(n * 0.02)):
        orders.append(random.choice(orders).copy())
    random.shuffle(orders)
    return pd.DataFrame(orders)


def generate_payments(n=10000, n_orders=10000):
    """Generate payment data linked to orders."""
    payments = []
    for i in range(1, n + 1):
        order_num = random.randint(1, n_orders)
        amount = round(random.uniform(9.99, 15000.00), 2)
        # ~1% negative
        if random.random() < 0.01:
            amount = -amount

        payments.append({
            "payment_id": f"PAY-{i:06d}",
            "order_id": f"ORD-{order_num:06d}",
            "method": random.choice(PAYMENT_METHODS),
            "amount": amount,
            "status": random.choices(PAYMENT_STATUSES, weights=[70, 15, 10, 5])[0],
            "processed_at": fake.date_time_between(start_date="-1y", end_date="now").isoformat(),
            "gateway_response": random.choice(["OK", "TIMEOUT", "ERROR", "OK", "OK", "OK"]),
        })
    return pd.DataFrame(payments)


def get_gold_configs():
    """SQL queries for Gold layer aggregations."""
    return [
        {
            "name": "sales_summary",
            "sources": ["silver_raw_orders"],
            "query": """
                SELECT
                    COALESCE(SUM(total), 0) as revenue,
                    COUNT(*) as total_orders,
                    AVG(total) as avg_order_value,
                    COUNT(DISTINCT customer_id) as unique_customers
                FROM silver_raw_orders
                WHERE _issues = '' AND status NOT IN ('cancelled', 'returned')
            """,
            "description": "Totals of all valid orders",
        },
        {
            "name": "daily_revenue",
            "sources": ["silver_raw_orders"],
            "query": """
                SELECT
                    DATE(order_date) as date,
                    COUNT(*) as total_orders,
                    SUM(CASE WHEN total > 0 THEN total ELSE 0 END) as revenue,
                    AVG(CASE WHEN total > 0 THEN total ELSE NULL END) as avg_order_value,
                    COUNT(DISTINCT customer_id) as unique_customers
                FROM silver_raw_orders
                WHERE _issues = '' AND status NOT IN ('cancelled', 'returned')
                GROUP BY DATE(order_date)
                ORDER BY date DESC
            """,
            "description": "Daily revenue aggregation from cleaned orders",
        },
        {
            "name": "customer_segments",
            "sources": ["silver_raw_customers", "silver_raw_orders"],
            "query": """
                SELECT
                    CASE
                        WHEN total_spent >= 50000 THEN 'VIP'
                        WHEN total_spent >= 10000 THEN 'Premium'
                        WHEN total_spent >= 1000 THEN 'Regular'
                        ELSE 'Novo'
                    END as segmento,
                    state,
                    COUNT(*) as customer_count,
                    SUM(total_orders) as total_orders,
                    SUM(total_spent) as total_spent,
                    AVG(avg_order_value) as avg_order_value
                FROM (
                    SELECT
                        c.customer_id,
                        c.state,
                        COUNT(o.order_id) as total_orders,
                        COALESCE(SUM(CASE WHEN o.total > 0 THEN o.total ELSE 0 END), 0) as total_spent,
                        AVG(CASE WHEN o.total > 0 THEN o.total ELSE NULL END) as avg_order_value
                    FROM silver_raw_customers c
                    LEFT JOIN silver_raw_orders o ON c.customer_id = o.customer_id
                        AND o._issues = '' AND o.status NOT IN ('cancelled', 'returned')
                    GROUP BY c.customer_id, c.state
                ) sub
                GROUP BY segmento, state
                ORDER BY total_spent DESC
            """,
            "description": "Customer segmentation by spending level and state",
        },
        {
            "name": "product_performance",
            "sources": ["silver_raw_products", "silver_raw_orders"],
            "query": """
                SELECT
                    p.category,
                    p.subcategory,
                    COUNT(o.order_id) as times_ordered,
                    SUM(o.quantity) as units_sold,
                    SUM(CASE WHEN o.total > 0 THEN o.total ELSE 0 END) as revenue,
                    AVG(CASE WHEN o.unit_price > 0 THEN o.unit_price ELSE NULL END) as avg_price
                FROM silver_raw_products p
                LEFT JOIN silver_raw_orders o ON p.product_id = o.product_id
                    AND o._issues = '' AND o.status NOT IN ('cancelled', 'returned')
                GROUP BY p.category, p.subcategory
                ORDER BY revenue DESC
            """,
            "description": "Product performance by category",
        },
        {
            "name": "payment_analysis",
            "sources": ["silver_raw_payments"],
            "query": """
                SELECT
                    method,
                    status,
                    COUNT(*) as transaction_count,
                    SUM(CASE WHEN amount > 0 THEN amount ELSE 0 END) as total_amount,
                    AVG(CASE WHEN amount > 0 THEN amount ELSE NULL END) as avg_amount
                FROM silver_raw_payments
                WHERE _issues = ''
                GROUP BY method, status
                ORDER BY total_amount DESC
            """,
            "description": "Payment analysis by method and status",
        },
    ]


def load_demo_dataset():
    """Generate and register the full demo dataset. Idempotent — safe to re-run."""
    session = get_session()
    sources = {}
    try:
        datasets = {
            "raw_orders": (generate_orders, {"n": 10000}),
            "raw_customers": (generate_customers, {"n": 2000}),
            "raw_products": (generate_products, {"n": 500}),
            "raw_payments": (generate_payments, {"n": 10000}),
        }
        for name, (gen_fn, kwargs) in datasets.items():
            df = gen_fn(**kwargs)
            # Upsert: update if exists, insert if not
            ds = session.query(DataSource).filter_by(name=name).first()
            if ds:
                ds.row_count = len(df)
                ds.original_schema = {"columns": list(df.columns)}
            else:
                ds = DataSource(
                    name=name, source_type="demo", description=f"Demo e-commerce {name}",
                    row_count=len(df), original_schema={"columns": list(df.columns)}
                )
                session.add(ds)
            session.commit()
            session.refresh(ds)
            sources[name] = {"source_id": ds.id, "df": df}
        return sources
    finally:
        session.close()
