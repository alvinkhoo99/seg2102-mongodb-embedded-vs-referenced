"""AC1 access-control test, end to end (Section III-C.7: authorization + keyfile + two RBAC users).

1. While logins are still off: create an admin user, the built-in-read user and the view-only user,
   and the orders_masked views in all six databases.
2. Restart mongod with --auth and a keyfile (required for an access-controlled replica set).
3. Run AC1 at every tier, then rebuild Section IV (standalone + inserted into the group report).
4. Restart mongod in normal mode so Compass and the other scripts keep working without a login.

The passwords are random test passwords for this local machine only. They are kept in
ac1_credentials.json in this folder - do NOT upload that file to GitHub.
"""
import base64
import glob
import json
import re
import os
import runpy
import secrets
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import config  # noqa: E402

os.makedirs("results", exist_ok=True)
_log = open(os.path.join("results", "ac1_log.txt"), "a", encoding="utf-8", buffering=1)


class _Tee:
    def __init__(self, *s):
        self.s = s

    def write(self, x):
        for st in self.s:
            st.write(x)
            st.flush()

    def flush(self):
        for st in self.s:
            st.flush()


sys.stdout = _Tee(sys.__stdout__, _log)
sys.stderr = _Tee(sys.__stderr__, _log)
print(f"\n##### AC1 run started {time.strftime('%Y-%m-%d %H:%M:%S')} #####")

CRED = os.path.join(HERE, "ac1_credentials.json")
KEYFILE = os.path.join(HERE, "mongo-keyfile")
DATA = os.path.join(HERE, "mongo-data")
GROUP_ORIGINAL = os.path.join(HERE, "SEG2102_group_report_original.docx")
GROUP_OUT = os.path.join(HERE, "SEG2102_Final_Assessment_with_Section_IV.docx")
DBS = [config.db_name(v, t) for t in config.TIERS for v in ("A", "B")]

if os.path.exists(CRED):
    cred = json.load(open(CRED))
else:
    cred = {"admin": ["ac1_admin", secrets.token_urlsafe(16)], "read": ["ac1_read_user", secrets.token_urlsafe(16)],
            "view": ["ac1_view_user", secrets.token_urlsafe(16)]}
    json.dump(cred, open(CRED, "w"), indent=2)

ADMIN_URI = (f"mongodb://{cred['admin'][0]}:{cred['admin'][1]}@localhost:27017/"
             "?replicaSet=rs0&authSource=admin")
os.environ.update(BENCH_MONGO_URI=ADMIN_URI, AC_READ_USER=cred["read"][0], AC_READ_PW=cred["read"][1],
                  AC_VIEW_USER=cred["view"][0], AC_VIEW_PW=cred["view"][1], AC_AUTH_SOURCE="admin")

from pymongo import MongoClient  # noqa: E402
from pymongo.errors import OperationFailure, PyMongoError  # noqa: E402


def mongod_exe():
    hits = sorted(glob.glob(r"C:\Program Files\MongoDB\Server\*\bin\mongod.exe"))
    if not hits:
        raise SystemExit("mongod.exe not found in C:\\Program Files\\MongoDB\\Server")
    return hits[-1]


def port_open():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", 27017)) == 0


def shutdown(client):
    try:
        client.admin.command("shutdown", force=True)
    except PyMongoError:
        pass  # the connection drops when the server stops - expected
    for _ in range(60):
        if not port_open():
            return
        time.sleep(1)
    raise SystemExit("MongoDB did not stop within 60 s - close the MongoDB window and run this again.")


def start(auth):
    args = [mongod_exe(), "--replSet", "rs0", "--dbpath", DATA, "--port", "27017", "--bind_ip", "localhost"]
    if auth:
        args += ["--auth", "--keyFile", KEYFILE]
    title = "MongoDB rs0 (LOGIN ON - AC1 test)" if auth else "MongoDB rs0 - KEEP THIS WINDOW OPEN"
    subprocess.Popen(["cmd", "/c", "start", title] + args, cwd=HERE)


def wait_primary(uri):
    for _ in range(90):
        try:
            c = MongoClient(uri, serverSelectionTimeoutMS=2000, directConnection=True)
            if c.admin.command("hello").get("isWritablePrimary"):
                return c
        except PyMongoError:
            pass
        time.sleep(1)
    raise SystemExit("MongoDB did not become primary within 90 s.")


def ensure_keyfile():
    """mongod accepts only base64 characters (A-Z a-z 0-9 + / =) in a keyfile."""
    ok = os.path.exists(KEYFILE) and re.fullmatch(r"[A-Za-z0-9+/=\s]{6,1024}", open(KEYFILE).read() or "")
    if not ok:
        with open(KEYFILE, "w") as fh:
            fh.write(base64.b64encode(secrets.token_bytes(600)).decode())


def step(msg):
    print(f"\n=== {msg} ===", flush=True)


# ---------------------------------------------------------------- 1. setup (logins still off)
step("1/5 Creating users, role and views")
ensure_keyfile()
if not port_open():
    # an earlier attempt already created the users and stopped the normal server
    print("MongoDB is not running - starting it with logins on (users already exist).")
    start(auth=True)
    wait_primary(ADMIN_URI.replace("replicaSet=rs0&", ""))
c = MongoClient("mongodb://localhost:27017/?directConnection=true", serverSelectionTimeoutMS=5000)
try:
    c.admin.command("usersInfo")
    auth_on = False
except OperationFailure:
    auth_on = True
if auth_on:
    print("Logins are already on - using the saved admin account.")
    c = wait_primary(ADMIN_URI.replace("replicaSet=rs0&", ""))
else:
    def upsert_user(name, pw, roles):
        try:
            c.admin.command("createUser", name, pwd=pw, roles=roles)
        except OperationFailure:
            c.admin.command("updateUser", name, pwd=pw, roles=roles)

    upsert_user(*cred["admin"], roles=["root"])
    upsert_user(*cred["read"], roles=[{"role": "read", "db": d} for d in DBS])
    privileges = [{"resource": {"db": d, "collection": "orders_masked"}, "actions": ["find"]} for d in DBS]
    try:
        c.admin.command("createRole", "ac1_orders_masked_reader", privileges=privileges, roles=[])
    except OperationFailure:
        c.admin.command("updateRole", "ac1_orders_masked_reader", privileges=privileges, roles=[])
    upsert_user(*cred["view"], roles=[{"role": "ac1_orders_masked_reader", "db": "admin"}])
    print("users: built-in read ->", cred["read"][0], "| view only ->", cred["view"][0])
    import bench
    bench.create_views(c)

    # ------------------------------------------------------------ 2. restart with logins on
    step("2/5 Restarting MongoDB with logins (auth + keyfile) switched on")
    shutdown(c)
    start(auth=True)
    c = wait_primary(ADMIN_URI.replace("replicaSet=rs0&", ""))
    print("MongoDB is running with authorization enabled.")

# ---------------------------------------------------------------- 3. AC1
step("3/5 Running AC1 at every tier")
ok = True
try:
    sys.argv = ["run_all.py", "--tests", "AC1"]
    runpy.run_path("bench.py", run_name="__main__")
except SystemExit as e:
    ok = e.code in (0, None)
except Exception as e:  # keep going so MongoDB is put back to normal mode
    print("AC1 error:", repr(e))
    ok = False

# ---------------------------------------------------------------- 4. rebuild Section IV
if ok:
    step("4/5 Rebuilding Section IV")
    sys.argv = ["make_report.py"]
    runpy.run_path("make_report.py", run_name="__main__")
    if os.path.exists(GROUP_ORIGINAL):
        try:
            sys.argv = ["make_report.py", "--insert-into", GROUP_ORIGINAL, "--out", GROUP_OUT]
            runpy.run_path("make_report.py", run_name="__main__")
        except PermissionError:
            print("Could not overwrite the group report - close it in Word and run this again.")

# ---------------------------------------------------------------- 5. back to normal mode
step("5/5 Restarting MongoDB in normal mode (no login needed)")
shutdown(c)
start(auth=False)
wait_primary("mongodb://localhost:27017/?directConnection=true")
print("MongoDB is back in normal mode. A new 'MongoDB rs0' window is open - keep it open.")
print("\nAC1 DONE." if ok else "\nAC1 FAILED - send Claude a screenshot.")
