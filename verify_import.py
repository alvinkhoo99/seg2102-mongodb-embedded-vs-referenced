"""Prints the document count of every collection in the six databases."""
from pymongo import MongoClient
import config

c = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=5000)
print(f"MongoDB {c.server_info()['version']}")
ok = True
for tier in config.TIERS:
    for v in ("A", "B"):
        db = c[config.db_name(v, tier)]
        counts = {n: db[n].estimated_document_count() for n in sorted(db.list_collection_names())}
        orders_ok = counts.get("orders") == tier
        ok &= orders_ok
        print(f"  {db.name:<26} {counts}  {'OK' if orders_ok else 'MISSING/INCOMPLETE'}")
print("\nIMPORT COMPLETE - all six databases loaded." if ok else "\nSomething is missing - send Claude a screenshot.")
