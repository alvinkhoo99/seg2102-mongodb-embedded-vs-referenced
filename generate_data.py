"""Generate the synthetic e-commerce dataset.

Creates four entities (customers, products, orders, order details) for each
tier and saves them as JSON Lines files under data/<tier>/. The same files
are later loaded into both schema versions, so Version A and Version B hold
exactly the same data.

Usage:
    python generate_data.py              # all tiers
    python generate_data.py --tier 10000 # one tier
"""

import argparse
import json
import os
import random
import time
from datetime import date, datetime, timedelta

from faker import Faker

import config


def make_customers(fake, rng, n):
    customers = []
    for i in range(1, n + 1):
        customers.append({
            "customer_id": i,
            "name": fake.name(),
            "email": f"user{i}@{fake.free_email_domain()}",
            "phone": fake.phone_number(),          # sensitive field (RBAC test)
            "address": {                           # sensitive field (RBAC test)
                "street": fake.street_address(),
                "city": fake.city(),
                "state": fake.state(),
                "postcode": fake.postcode(),
            },
            # fixed range (not relative to today) so reruns give the same data
            "created_at": (date(2022, 1, 1)
                           + timedelta(days=rng.randint(0, 729))).isoformat(),
        })
    return customers


def make_products(fake, rng, n):
    products = []
    for i in range(1, n + 1):
        products.append({
            "product_id": i,
            "name": f"{fake.color_name()} {fake.word().title()} {rng.randint(100, 999)}",
            "category": rng.choice(config.PRODUCT_CATEGORIES),
            "price": round(rng.uniform(5, 500), 2),
            "description": fake.sentence(nb_words=12),
        })
    return products


def make_orders(rng, n_orders, n_customers, products):
    start = datetime.fromisoformat(config.ORDER_DATE_RANGE[0])
    end = datetime.fromisoformat(config.ORDER_DATE_RANGE[1])
    span = int((end - start).total_seconds())

    orders, details = [], []
    detail_id = 1
    for order_id in range(1, n_orders + 1):
        n_items = rng.randint(*config.ITEMS_PER_ORDER)
        chosen = rng.sample(products, n_items)
        total = 0.0
        for p in chosen:
            qty = rng.randint(1, 4)
            total += p["price"] * qty
            details.append({
                "detail_id": detail_id,
                "order_id": order_id,
                "product_id": p["product_id"],
                "quantity": qty,
                "unit_price": p["price"],   # price at the time of the order
            })
            detail_id += 1
        order_date = start + timedelta(seconds=rng.randint(0, span))
        orders.append({
            "order_id": order_id,
            "customer_id": rng.randint(1, n_customers),
            "order_date": order_date.isoformat(timespec="seconds"),
            "status": rng.choice(config.ORDER_STATUSES),
            "total_amount": round(total, 2),
        })
    return orders, details


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def generate_tier(n_orders):
    # Re-seed per tier so each tier can be rebuilt on its own.
    rng = random.Random(config.RANDOM_SEED + n_orders)
    fake = Faker("en_US")
    fake.seed_instance(config.RANDOM_SEED + n_orders)

    n_customers, n_products, _ = config.tier_counts(n_orders)
    t0 = time.perf_counter()

    customers = make_customers(fake, rng, n_customers)
    products = make_products(fake, rng, n_products)
    orders, details = make_orders(rng, n_orders, n_customers, products)

    out_dir = os.path.join(config.DATA_DIR, str(n_orders))
    os.makedirs(out_dir, exist_ok=True)
    write_jsonl(os.path.join(out_dir, "customers.jsonl"), customers)
    write_jsonl(os.path.join(out_dir, "products.jsonl"), products)
    write_jsonl(os.path.join(out_dir, "orders.jsonl"), orders)
    write_jsonl(os.path.join(out_dir, "order_details.jsonl"), details)

    print(f"Tier {n_orders:,}: {len(customers):,} customers, "
          f"{len(products):,} products, {len(orders):,} orders, "
          f"{len(details):,} order details "
          f"({time.perf_counter() - t0:.1f}s) -> {out_dir}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tier", type=int, choices=config.TIERS,
                        help="generate one tier only")
    args = parser.parse_args()
    for n in ([args.tier] if args.tier else config.TIERS):
        generate_tier(n)


if __name__ == "__main__":
    main()
