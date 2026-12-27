"""Turns the freshly started mongod into replica set rs0 (needed for transactions)."""
import time
from pymongo import MongoClient
from pymongo.errors import OperationFailure

c = MongoClient("mongodb://localhost:27017/?directConnection=true", serverSelectionTimeoutMS=20000)
c.admin.command("ping")
try:
    c.admin.command("replSetGetStatus")
    print("Replica set rs0 already initialised.")
except OperationFailure:
    print("Initialising replica set rs0 ...")
    c.admin.command("replSetInitiate", {"_id": "rs0", "members": [{"_id": 0, "host": "localhost:27017"}]})
for _ in range(60):
    if c.admin.command("hello").get("isWritablePrimary"):
        print("rs0 is PRIMARY - ready.")
        break
    time.sleep(1)
else:
    raise SystemExit("rs0 did not become primary within 60 s")
