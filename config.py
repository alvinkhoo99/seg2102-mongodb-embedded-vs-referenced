"""Shared settings for the SEG2102 MongoDB schema study.

Every script imports these values so that data generation, loading and
benchmarking all use the same sizes, seed and connection string.
"""

# MongoDB runs locally as a single-node replica set (needed for transactions).
MONGO_URI = "mongodb://localhost:27017/?replicaSet=rs0"

# Fixed seed so the same dataset can be rebuilt exactly.
RANDOM_SEED = 42

# Dataset tiers, measured in number of orders.
TIERS = [10_000, 50_000, 250_000]

# Entity counts grow with the tier so the ratios stay the same at every size.
CUSTOMERS_PER_ORDER = 0.2   # 1 customer for every 5 orders on average
PRODUCTS_PER_ORDER = 0.02   # 1 product for every 50 orders
MIN_PRODUCTS = 200
ITEMS_PER_ORDER = (1, 5)    # each order has 1 to 5 line items

ORDER_DATE_RANGE = ("2024-01-01", "2026-06-30")
ORDER_STATUSES = ["pending", "paid", "shipped", "delivered", "cancelled"]
PRODUCT_CATEGORIES = [
    "Electronics", "Home & Kitchen", "Fashion", "Beauty", "Sports",
    "Books", "Toys", "Groceries", "Health", "Automotive",
]

# Folder where generated JSON Lines files are written.
DATA_DIR = "data"

# Rows sent to MongoDB per insert_many call while loading.
BATCH_SIZE = 5_000


def tier_counts(n_orders):
    """Return (customers, products, orders) for a tier."""
    customers = int(n_orders * CUSTOMERS_PER_ORDER)
    products = max(MIN_PRODUCTS, int(n_orders * PRODUCTS_PER_ORDER))
    return customers, products, n_orders


def db_name(version, n_orders):
    """Database name for a schema version and tier, e.g. ecom_embedded_10k."""
    label = "embedded" if version == "A" else "referenced"
    return f"ecom_{label}_{n_orders // 1000}k"
