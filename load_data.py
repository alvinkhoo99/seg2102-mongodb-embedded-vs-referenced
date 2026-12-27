"""Load a generated tier into MongoDB as Version A, Version B, or both.

Version A (embedded): each order document carries a copy of the customer
details and a copy of every product it contains.
Version B (referenced): orders and order details sit in their own
collections and point to customers and products by ID.

Both versions also keep customers and products collections as the master
record, so an update to a customer or product can be compared fairly.

Usage:
    python load_data.py --tier 10000            # both versions
    python load_data.py --tier 10000 --version A
"""

import argparse
import json
import os
import time
from datetime import datetime

from pymongo import ASCENDING, MongoClient

import config


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def load_tier_files(n_orders):
    folder = os.path.join(config.DATA_DIR, str(n_orders))
    if not os.path.isdir(folder):
        raise SystemExit(f"No data for tier {n_orders}. "
                         f"Run: python generate_data.py --tier {n_orders}")
    data = {name: read_jsonl(os.path.join(folder, f"{name}.jsonl"))
            for name in ("customers", "products", "orders", "order_details")}
    for o in data["orders"]:
        o["order_date"] = datetime.fromisoformat(o["order_date"])
    return data


def insert_in_batches(collection, docs):
    for i in range(0, len(docs), config.BATCH_SIZE):
        collection.insert_many(docs[i:i + config.BATCH_SIZE], ordered=False)


def master_docs(data):
    customers = [{"_id": c["customer_id"], **{k: v for k, v in c.items()
                                              if k != "customer_id"}}
                 for c in data["customers"]]
    products = [{"_id": p["product_id"], **{k: v for k, v in p.items()
                                             if k != "product_id"}}
                for p in data["products"]]
    return customers, products


def build_version_a(db, data):
    customers, products = master_docs(data)
    cust_by_id = {c["customer_id"]: c for c in data["customers"]}
    prod_by_id = {p["product_id"]: p for p in data["products"]}

    items_by_order = {}
    for d in data["order_details"]:
        p = prod_by_id[d["product_id"]]
        items_by_order.setdefault(d["order_id"], []).append({
            "product_id": p["product_id"],
            "name": p["name"],
            "category": p["category"],
            "price": p["price"],           # embedded copy of the product price
            "quantity": d["quantity"],
            "unit_price": d["unit_price"],
        })

    orders = []
    for o in data["orders"]:
        c = cust_by_id[o["customer_id"]]
        orders.append({
            "_id": o["order_id"],
            "order_date": o["order_date"],
            "status": o["status"],
            "total_amount": o["total_amount"],
            "customer": {                  # embedded copy of the customer
                "customer_id": c["customer_id"],
                "name": c["name"],
                "email": c["email"],
                "phone": c["phone"],
                "address": c["address"],
            },
            "items": items_by_order[o["order_id"]],
        })

    insert_in_batches(db.customers, customers)
    insert_in_batches(db.products, products)
    insert_in_batches(db.orders, orders)

    db.orders.create_index([("customer.customer_id", ASCENDING)])
    db.orders.create_index([("items.product_id", ASCENDING)])
    db.orders.create_index([("order_date", ASCENDING)])


def build_version_b(db, data):
    customers, products = master_docs(data)
    orders = [{
        "_id": o["order_id"],
        "customer_id": o["customer_id"],
        "order_date": o["order_date"],
        "status": o["status"],
        "total_amount": o["total_amount"],
    } for o in data["orders"]]
    details = [{
        "_id": d["detail_id"],
        "order_id": d["order_id"],
        "product_id": d["product_id"],
        "quantity": d["quantity"],
        "unit_price": d["unit_price"],
    } for d in data["order_details"]]

    insert_in_batches(db.customers, customers)
    insert_in_batches(db.products, products)
    insert_in_batches(db.orders, orders)
    insert_in_batches(db.order_details, details)

    # Same lookup fields as Version A, placed where Version B stores them.
    db.orders.create_index([("customer_id", ASCENDING)])
    db.order_details.create_index([("order_id", ASCENDING)])
    db.order_details.create_index([("product_id", ASCENDING)])
    db.orders.create_index([("order_date", ASCENDING)])


def summarise(db):
    stats = db.command("dbStats", scale=1024 * 1024)
    counts = {name: db[name].count_documents({})
              for name in sorted(db.list_collection_names())}
    print(f"  collections: {counts}")
    print(f"  data size: {stats['dataSize']:.2f} MB, "
          f"storage size: {stats['storageSize']:.2f} MB, "
          f"index size: {stats['indexSize']:.2f} MB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier", type=int, choices=config.TIERS, required=True)
    parser.add_argument("--version", choices=["A", "B", "both"], default="both")
    args = parser.parse_args()

    client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    data = load_tier_files(args.tier)

    versions = ["A", "B"] if args.version == "both" else [args.version]
    for v in versions:
        name = config.db_name(v, args.tier)
        client.drop_database(name)         # start clean every time
        db = client[name]
        t0 = time.perf_counter()
        (build_version_a if v == "A" else build_version_b)(db, data)
        print(f"Version {v} loaded into '{name}' "
              f"in {time.perf_counter() - t0:.1f}s")
        summarise(db)

    client.close()


if __name__ == "__main__":
    main()
