"""Benchmarks for Section IV (Member 3). Follows Section III-C.7 / C.8 and the handover rules.

Tests: R1 fetch one order, R2 customer order history, W1 bulk insert, U1 product price
change, U2 customer address change, T1 create one order (transaction overhead),
S1 storage, AC1 access control.

Usage (on the machine listed in Table IV, MongoDB running as replica set rs0):
    python bench.py                         # all tests except AC1, all three tiers
    python bench.py --tiers 10000           # quick check on the smallest tier
    python bench.py --tests R1 R2           # only some tests (results are merged)
    python bench.py --create-views          # once logins are on: create orders_masked views
    python bench.py --tests AC1             # after Member 2 created the two AC1 users

Run rules implemented here (numbers refer to the handover):
  1 both versions, all tiers      2 10 untimed warm-ups          3 5 trials x 100 ops
  4 perf_counter, cursors list()  5 seeded IDs, same for A and B  6 alternate A/B order
  7 undo after every trial        8 100-order equality check      9 explain(): IXSCAN, no COLLSCAN
 10 rerun if trial means vary     11 (operator: close apps, plug in)
"""
import argparse
import copy
import csv
import json
import os
import platform
import random
import statistics
import sys
import time
from datetime import datetime, timezone

import pymongo
from pymongo import MongoClient
from pymongo.errors import OperationFailure

import bench_config as B
import config

ALL_TESTS = ["R1", "R2", "W1", "U1", "U2", "T1", "S1", "AC1"]
DEFAULT_TESTS = ["S1", "R1", "R2", "W1", "U1", "U2", "T1"]  # S1 first: measure storage before update churn


# ====================================================================== output
class Store:
    """Keeps every output row and merges with earlier runs (so tests can be rerun one at a time)."""
    FILES = {
        "raw": "raw_timings.csv",
        "summary": "summary.csv",
        "integrity": "update_integrity.csv",
        "plans": "plan_checks.csv",
        "validation": "validation.csv",
        "storage": "storage_summary.csv",
        "ac": "access_control.csv",
        "discarded": "raw_timings_discarded.csv",
    }
    RAW_COLS = ["tier", "version", "test", "trial", "op_no", "latency_ms", "docs_examined"]

    def __init__(self):
        os.makedirs(B.RESULTS_DIR, exist_ok=True)
        self.rows = {k: self._read(k) for k in self.FILES}

    def _path(self, k):
        return os.path.join(B.RESULTS_DIR, self.FILES[k])

    def _read(self, k):
        if not os.path.exists(self._path(k)):
            return []
        with open(self._path(k), newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def replace(self, k, tier, tests, new_rows):
        """Drop old rows for (tier, test family) then add the new ones."""
        def fam(t):
            return str(t).split("_")[0][:2]
        tests = {fam(t) for t in tests}
        self.rows[k] = [r for r in self.rows[k]
                        if not (str(r.get("tier")) == str(tier) and fam(r.get("test", "")) in tests)]
        self.rows[k].extend(new_rows)

    def add(self, k, rows):
        self.rows[k].extend(rows)

    def save(self):
        for k, rows in self.rows.items():
            if not rows:
                continue
            cols = list(self.RAW_COLS) if k in ("raw", "discarded") else []
            for r in rows:
                for c in r:
                    if c not in cols:
                        cols.append(c)
            with open(self._path(k), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)


def now_ms(t0):
    return (time.perf_counter() - t0) * 1000.0


def p95(xs):
    return statistics.quantiles(xs, n=100, method="inclusive")[94] if len(xs) > 1 else xs[0]


def ids_for(tier, test, population, k):
    """Rule 5: seeded list, identical for Version A and Version B."""
    rng = random.Random(f"{B.ID_SEED}:{tier}:{test}")
    return [rng.choice(population) for _ in range(k)]


def tier_label(tier):
    return f"{tier // 1000}k"


# ====================================================================== queries
def pipe_b_full(match):
    """Version B reassembly of a full order: customer, order details and products."""
    return [
        {"$match": match},
        {"$lookup": {"from": "customers", "localField": "customer_id", "foreignField": "_id", "as": "customer"}},
        {"$unwind": "$customer"},
        {"$lookup": {"from": "order_details", "localField": "_id", "foreignField": "order_id", "as": "items"}},
        {"$lookup": {"from": "products", "localField": "items.product_id", "foreignField": "_id", "as": "products"}},
    ]


def walk(obj, key):
    """All values of `key` anywhere inside an explain document."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                out.append(v)
            out.extend(walk(v, key))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(walk(v, key))
    return out


def explain(db, cmd):
    ex = db.command("explain", cmd, verbosity="executionStats")
    docs = sum(v for v in walk(ex, "totalDocsExamined") if isinstance(v, (int, float)))
    stages = set(s for s in walk(ex, "stage") if isinstance(s, str))
    collscans = sum(v for v in walk(ex, "collectionScans") if isinstance(v, (int, float)))
    idx = set()
    for v in walk(ex, "indexName") + [i for lst in walk(ex, "indexesUsed") if isinstance(lst, list) for i in lst]:
        idx.add(str(v))
    return int(docs), stages, int(collscans), idx


# ====================================================================== test runner
class Runner:
    def __init__(self, client, store):
        self.c, self.s = client, store

    def db(self, v, tier):
        return self.c[config.db_name(v, tier)]

    def run(self, tier, test, ops, keys, warm_keys, undo, explain_fn=None):
        """Generic timed test.

        ops[v](key, op_no, trial) -> list of (test_name, latency_ms, extra_dict)
        undo[v]() restores the database after warm-up and after every trial (rule 7).
        explain_fn(v, key) -> (docs_examined, stages, collscans, indexes) for read tests (rule 9).
        """
        for attempt in range(1, B.MAX_RERUNS + 2):
            raw, integ, plans, pending = [], [], {}, []
            try:
                for v in ("A", "B"):                                    # rule 2
                    for i, k in enumerate(warm_keys):
                        ops[v](k, -1 - i, 0)
                    undo[v]()
                for trial in range(1, B.TRIALS + 1):                     # rule 3
                    order = ("A", "B") if trial % 2 else ("B", "A")      # rule 6
                    for v in order:
                        try:
                            for op_no, k in enumerate(keys[trial - 1], start=1):
                                for name, ms, extra in ops[v](k, op_no, trial):
                                    row = {"tier": tier, "version": v, "test": name, "trial": trial,
                                           "op_no": op_no, "latency_ms": round(ms, 4), "docs_examined": ""}
                                    raw.append(row)
                                    if explain_fn:
                                        pending.append((row, v, name, k))
                                    if extra:
                                        integ.append({"tier": tier, "version": v, "test": name, "trial": trial,
                                                      "op_no": op_no, "target_id": k, **extra})
                        finally:
                            undo[v]()                                     # rule 7
            except BaseException:
                for v in ("A", "B"):
                    undo[v]()
                raise
            # Rule 9: explain every timed read AFTER the timed trials, so it cannot affect timings.
            for row, v, name, k in pending:
                d, st, cs, ix = explain_fn(v, k)
                row["docs_examined"] = d
                p = plans.setdefault((v, name), {"n": 0, "collscan_ops": 0, "stages": set(), "indexes": set()})
                p["n"] += 1
                p["collscan_ops"] += int(cs > 0 or "COLLSCAN" in st)
                p["stages"] |= st
                p["indexes"] |= ix
            summary, unstable = self.summarise(tier, raw)
            if not unstable or attempt > B.MAX_RERUNS:
                for r in summary:
                    r["attempts"] = attempt
                    r["unstable_after_reruns"] = "yes" if unstable else "no"
                self.s.replace("raw", tier, [test], raw)
                self.s.replace("summary", tier, [test], summary)
                if integ:
                    self.s.replace("integrity", tier, [test], integ)
                if plans:
                    prow = [{"tier": tier, "version": v, "test": n, "ops_explained": p["n"],
                             "ops_with_collscan": p["collscan_ops"],
                             "uses_index": "yes" if p["collscan_ops"] == 0 and p["indexes"] else "NO",
                             "stages_seen": " ".join(sorted(p["stages"])),
                             "indexes_used": " ".join(sorted(p["indexes"]))} for (v, n), p in plans.items()]
                    self.s.replace("plans", tier, [test], prow)
                    for r in prow:
                        if r["uses_index"] != "yes":
                            print(f"  !! rule 9: {r['version']} {r['test']} shows COLLSCAN or no index - check plan_checks.csv")
                self.s.save()
                for r in summary:
                    print(f"  {r['version']} {r['test']:<10} mean {float(r['mean_ms']):9.3f} ms  "
                          f"p95 {float(r['p95_ms']):9.3f} ms  CV {r['trial_mean_cv_pct']}%  attempt {attempt}")
                return
            print(f"  rule 10: trial means vary (> {B.RERUN_CV_PCT}% CV) for {unstable} - rerunning {test}")
            self.s.add("discarded", [dict(r, attempt=attempt) for r in raw])

    def summarise(self, tier, raw):
        groups = {}
        for r in raw:
            groups.setdefault((r["version"], r["test"]), []).append(r)
        out, unstable = [], []
        for (v, name), rows in groups.items():
            lat = [r["latency_ms"] for r in rows]
            tmeans = [statistics.mean([r["latency_ms"] for r in rows if r["trial"] == t])
                      for t in range(1, B.TRIALS + 1)]
            sd = statistics.stdev(tmeans) if len(tmeans) > 1 else 0.0
            cv = 100 * sd / statistics.mean(tmeans) if statistics.mean(tmeans) else 0.0
            row = {"tier": tier, "version": v, "test": name, "n_ops": len(lat),
                   "mean_ms": round(statistics.mean(lat), 4), "p95_ms": round(p95(lat), 4),
                   "median_ms": round(statistics.median(lat), 4)}
            for t, m in enumerate(tmeans, 1):
                row[f"trial{t}_mean_ms"] = round(m, 4)
            row["trial_mean_sd_ms"] = round(sd, 4)
            row["trial_mean_cv_pct"] = round(cv, 1)
            docs = [r["docs_examined"] for r in rows if r["docs_examined"] != ""]
            row["docs_examined_mean"] = round(statistics.mean(docs), 2) if docs else ""
            if name == "W1":
                row["throughput_orders_per_s"] = round(B.BULK_BATCH * len(lat) / (sum(lat) / 1000), 1)
            out.append(row)
            if cv > B.RERUN_CV_PCT:
                unstable.append(f"{v}/{name}")
        return out, unstable


# ====================================================================== rule 8
def validate(client, tier, store):
    a, b = client[config.db_name("A", tier)], client[config.db_name("B", tier)]
    ids = ids_for(tier, "validation", list(range(1, tier + 1)), B.VALIDATION_SAMPLE)
    rows, bad = [], 0
    for oid in ids:
        da = a.orders.find_one({"_id": oid})
        db_ = list(b.orders.aggregate(pipe_b_full({"_id": oid})))
        if not da or not db_:
            rows.append({"tier": tier, "order_id": oid, "customer_match": False, "items_match": False,
                         "total_match": False})
            bad += 1
            continue
        db_ = db_[0]
        ca, cb = da["customer"], db_["customer"]
        cust = (ca["customer_id"] == cb["_id"] and all(ca[f] == cb[f] for f in ("name", "email", "phone", "address")))
        prod = {p["_id"]: p for p in db_["products"]}
        ia = sorted((i["product_id"], i["quantity"], i["unit_price"], i["name"], i["category"], i["price"])
                    for i in da["items"])
        ib = sorted((d["product_id"], d["quantity"], d["unit_price"], prod[d["product_id"]]["name"],
                     prod[d["product_id"]]["category"], prod[d["product_id"]]["price"]) for d in db_["items"])
        tot = da["total_amount"] == db_["total_amount"]
        ok = cust and ia == ib and tot
        bad += not ok
        rows.append({"tier": tier, "order_id": oid, "customer_match": cust, "items_match": ia == ib,
                     "total_match": tot})
    store.replace("validation", tier, [""], rows)
    store.save()
    print(f"  rule 8: {len(ids) - bad}/{len(ids)} sampled orders identical in A and B")
    return bad == 0


def preflight(client, tier):
    """Clean leftovers from an interrupted run and confirm the loaded sizes."""
    nc, np_, no = config.tier_counts(tier)
    for v in ("A", "B"):
        db = client[config.db_name(v, tier)]
        db.orders.delete_many({"_id": {"$gte": B.TEST_ID_START}})
        if v == "B":
            db.order_details.delete_many({"_id": {"$gte": B.TEST_ID_START}})
        n = db.orders.estimated_document_count()
        if n != no:
            raise SystemExit(f"{db.name}.orders has {n} documents, expected {no}. Reload with load_data.py.")


# ====================================================================== the tests
def test_R(run, tier, test):
    a, b = run.db("A", tier), run.db("B", tier)
    nc, _, no = config.tier_counts(tier)
    pop = list(range(1, (no if test == "R1" else nc) + 1))
    allk = ids_for(tier, test, pop, B.WARMUP_RUNS + B.TRIALS * B.OPS_PER_TRIAL)
    warm, keys = allk[:B.WARMUP_RUNS], [allk[B.WARMUP_RUNS + t * B.OPS_PER_TRIAL:
                                             B.WARMUP_RUNS + (t + 1) * B.OPS_PER_TRIAL] for t in range(B.TRIALS)]
    a_filter = (lambda k: {"_id": k}) if test == "R1" else (lambda k: {"customer.customer_id": k})
    b_match = (lambda k: {"_id": k}) if test == "R1" else (lambda k: {"customer_id": k})

    def op_a(k, *_):
        t0 = time.perf_counter()
        if test == "R1":
            a.orders.find_one(a_filter(k))
        else:
            list(a.orders.find(a_filter(k)))
        return [(test, now_ms(t0), None)]

    def op_b(k, *_):
        t0 = time.perf_counter()
        list(b.orders.aggregate(pipe_b_full(b_match(k))))
        return [(test, now_ms(t0), None)]

    def ex(v, k):
        if v == "A":
            cmd = {"find": "orders", "filter": a_filter(k)}
            if test == "R1":
                cmd["limit"] = 1
            return explain(a, cmd)
        return explain(b, {"aggregate": "orders", "pipeline": pipe_b_full(b_match(k)), "cursor": {}})

    nothing = {"A": lambda: None, "B": lambda: None}
    run.run(tier, test, {"A": op_a, "B": op_b}, keys, warm, nothing, ex)


def _templates(run, tier, n=200):
    """Existing orders used as content for new test orders (same templates for A and B)."""
    a, b = run.db("A", tier), run.db("B", tier)
    tids = ids_for(tier, "templates", list(range(1, tier + 1)), n)
    ta = {d["_id"]: d for d in a.orders.find({"_id": {"$in": tids}})}
    tb = {d["_id"]: d for d in b.orders.find({"_id": {"$in": tids}})}
    det = {}
    for d in b.order_details.find({"order_id": {"$in": tids}}):
        det.setdefault(d["order_id"], []).append(d)
    return tids, ta, tb, det


def _new_docs(tid, new_oid, ta, tb, det, next_detail_id):
    da = copy.deepcopy(ta[tid])
    da["_id"] = new_oid
    ob = dict(tb[tid], _id=new_oid)
    ds = []
    for d in det[tid]:
        ds.append(dict(d, _id=next_detail_id, order_id=new_oid))
        next_detail_id += 1
    return da, ob, ds, next_detail_id


def _clean_new(run, tier):
    def undo_a():
        run.db("A", tier).orders.delete_many({"_id": {"$gte": B.TEST_ID_START}})

    def undo_b():
        db = run.db("B", tier)
        db.orders.delete_many({"_id": {"$gte": B.TEST_ID_START}})
        db.order_details.delete_many({"_id": {"$gte": B.TEST_ID_START}})
    return {"A": undo_a, "B": undo_b}


def test_W1(run, tier):
    a, b = run.db("A", tier), run.db("B", tier)
    tids, ta, tb, det = _templates(run, tier)
    n_ops = B.WARMUP_RUNS + B.TRIALS * B.OPS_PER_TRIAL
    plan = ids_for(tier, "W1", tids, n_ops * B.BULK_BATCH)   # template for every new order
    warm = list(range(B.WARMUP_RUNS))
    keys = [list(range(B.WARMUP_RUNS + t * B.OPS_PER_TRIAL, B.WARMUP_RUNS + (t + 1) * B.OPS_PER_TRIAL))
            for t in range(B.TRIALS)]

    def batch(op_index):
        """Same new IDs and content for A and B; IDs restart after every undo."""
        oid0 = B.TEST_ID_START + (op_index % B.OPS_PER_TRIAL if op_index >= B.WARMUP_RUNS else op_index) * B.BULK_BATCH
        did = B.TEST_ID_START + (oid0 - B.TEST_ID_START) * 5
        A_, B_o, B_d = [], [], []
        for j in range(B.BULK_BATCH):
            tid = plan[op_index * B.BULK_BATCH + j]
            da, ob, ds, did = _new_docs(tid, oid0 + j, ta, tb, det, did)
            A_.append(da)
            B_o.append(ob)
            B_d.extend(ds)
        return A_, B_o, B_d

    def op_a(k, *_):
        docs, _, _ = batch(k)
        t0 = time.perf_counter()
        a.orders.insert_many(docs, ordered=False)
        return [("W1", now_ms(t0), None)]

    def op_b(k, *_):
        _, o, d = batch(k)
        t0 = time.perf_counter()
        b.orders.insert_many(o, ordered=False)
        b.order_details.insert_many(d, ordered=False)
        return [("W1", now_ms(t0), None)]

    run.run(tier, "W1", {"A": op_a, "B": op_b}, keys, warm, _clean_new(run, tier))


def test_T1(run, tier):
    a, b = run.db("A", tier), run.db("B", tier)
    tids, ta, tb, det = _templates(run, tier)
    allk = ids_for(tier, "T1", tids, B.WARMUP_RUNS + B.TRIALS * B.OPS_PER_TRIAL)
    warm, keys = allk[:B.WARMUP_RUNS], [allk[B.WARMUP_RUNS + t * B.OPS_PER_TRIAL:
                                             B.WARMUP_RUNS + (t + 1) * B.OPS_PER_TRIAL] for t in range(B.TRIALS)]

    def ids(op_no, slot):
        base = B.TEST_ID_START + (abs(op_no) * 2 + slot)
        return base, B.TEST_ID_START + (abs(op_no) * 2 + slot) * 5

    def op_a(tid, op_no, _t):
        oid, _ = ids(op_no, 0)
        da, _, _, _ = _new_docs(tid, oid, ta, tb, det, 0)
        t0 = time.perf_counter()
        a.orders.insert_one(da)
        return [("T1", now_ms(t0), None)]

    def op_b(tid, op_no, _t):
        out = []
        # alternate which variant goes first to avoid ordering bias
        variants = ("no_txn", "txn") if op_no % 2 else ("txn", "no_txn")
        for slot, var in enumerate(variants):
            oid, did = ids(op_no, slot)
            _, ob, ds, _ = _new_docs(tid, oid, ta, tb, det, did)
            if var == "no_txn":
                t0 = time.perf_counter()
                b.orders.insert_one(ob)
                b.order_details.insert_many(ds)
                out.append(("T1_no_txn", now_ms(t0), None))
            else:
                with run.c.start_session() as s:
                    t0 = time.perf_counter()
                    s.with_transaction(lambda ss: (b.orders.insert_one(ob, session=ss),
                                                   b.order_details.insert_many(ds, session=ss)))
                    out.append(("T1_txn", now_ms(t0), None))
        return out

    run.run(tier, "T1", {"A": op_a, "B": op_b}, keys, warm, _clean_new(run, tier))


def test_U(run, tier, test):
    a, b = run.db("A", tier), run.db("B", tier)
    nc, np_, _ = config.tier_counts(tier)
    coll = "products" if test == "U1" else "customers"
    pop = list(range(1, (np_ if test == "U1" else nc) + 1))
    allk = ids_for(tier, test, pop, B.WARMUP_RUNS + B.TRIALS * B.OPS_PER_TRIAL)
    warm, keys = allk[:B.WARMUP_RUNS], [allk[B.WARMUP_RUNS + t * B.OPS_PER_TRIAL:
                                             B.WARMUP_RUNS + (t + 1) * B.OPS_PER_TRIAL] for t in range(B.TRIALS)]
    field = "price" if test == "U1" else "address"
    orig = {d["_id"]: d[field] for d in a[coll].find({"_id": {"$in": list(set(allk))}}, {field: 1})}
    touched = {"A": set(), "B": set()}

    def value(k, n):  # n-th distinct test value for entity k
        n = abs(n)
        if test == "U1":
            return round(orig[k] + 1.11 * n, 2)
        return dict(orig[k], street=f"TEST-{n} {orig[k]['street']}")

    def copies_filter(k):
        return {"items.product_id": k} if test == "U1" else {"customer.customer_id": k}

    def copies_update(val):
        return {"$set": {"items.$[e].price": val}} if test == "U1" else {"$set": {"customer.address": val}}

    def af(k):
        return [{"e.product_id": k}] if test == "U1" else None

    def stale(k, val):
        if test == "U1":
            return a.orders.count_documents({"items": {"$elemMatch": {"product_id": k, "price": {"$ne": val}}}})
        return a.orders.count_documents({"customer.customer_id": k, "customer.address": {"$ne": val}})

    def op_a(k, op_no, _t):
        touched["A"].add(k)
        v1, v2 = value(k, 2 * abs(op_no) + 1), value(k, 2 * abs(op_no) + 2)
        # (a) master record only -> embedded copies go stale
        t0 = time.perf_counter()
        r = a[coll].update_one({"_id": k}, {"$set": {field: v1}})
        ms_a = now_ms(t0)
        st_a = stale(k, v1)                                   # untimed check
        # (b) master record plus every embedded copy
        t0 = time.perf_counter()
        r1 = a[coll].update_one({"_id": k}, {"$set": {field: v2}})
        r2 = a.orders.update_many(copies_filter(k), copies_update(v2), array_filters=af(k))
        ms_b = now_ms(t0)
        st_b = stale(k, v2)
        return [(f"{test}a", ms_a, {"docs_modified": r.modified_count, "stale_copies": st_a}),
                (f"{test}b", ms_b, {"docs_modified": r1.modified_count + r2.modified_count, "stale_copies": st_b})]

    def op_b(k, op_no, _t):
        touched["B"].add(k)
        t0 = time.perf_counter()
        r = b[coll].update_one({"_id": k}, {"$set": {field: value(k, 2 * abs(op_no) + 1)}})
        return [(test, now_ms(t0), {"docs_modified": r.modified_count, "stale_copies": 0})]

    def undo_a():
        for k in touched["A"]:
            a[coll].update_one({"_id": k}, {"$set": {field: orig[k]}})
            a.orders.update_many(copies_filter(k), copies_update(orig[k]), array_filters=af(k))
        touched["A"].clear()

    def undo_b():
        for k in touched["B"]:
            b[coll].update_one({"_id": k}, {"$set": {field: orig[k]}})
        touched["B"].clear()

    run.run(tier, test, {"A": op_a, "B": op_b}, keys, warm, {"A": undo_a, "B": undo_b})


def test_S1(client, tier, store):
    try:
        client.admin.command("fsync")
    except OperationFailure as e:
        print("  fsync not permitted:", e)
    rows, full = [], {}
    for v in ("A", "B"):
        db = client[config.db_name(v, tier)]
        dbs = db.command("dbStats")
        full[db.name] = {"dbStats": dbs, "collStats": {}}
        for coll in sorted(n for n in db.list_collection_names() if not n.startswith("system.") and n != B.VIEW_NAME):
            cs = next(db[coll].aggregate([{"$collStats": {"storageStats": {}}}]))
            full[db.name]["collStats"][coll] = cs
            ss = cs["storageStats"]
            rows.append({"tier": tier, "version": v, "test": "S1", "collection": coll, "count": ss.get("count"),
                         "data_mb": round(ss.get("size", 0) / 2**20, 3),
                         "storage_mb": round(ss.get("storageSize", 0) / 2**20, 3),
                         "index_mb": round(ss.get("totalIndexSize", 0) / 2**20, 3),
                         "avg_doc_bytes": ss.get("avgObjSize")})
        rows.append({"tier": tier, "version": v, "test": "S1", "collection": "_database_total",
                     "count": dbs.get("objects"), "data_mb": round(dbs["dataSize"] / 2**20, 3),
                     "storage_mb": round(dbs["storageSize"] / 2**20, 3),
                     "index_mb": round(dbs["indexSize"] / 2**20, 3), "avg_doc_bytes": round(dbs.get("avgObjSize", 0), 1)})
        if v == "A":
            big = next(db.orders.aggregate([{"$project": {"s": {"$bsonSize": "$$ROOT"}}},
                                            {"$sort": {"s": -1}}, {"$limit": 1}], allowDiskUse=True))
            rows.append({"tier": tier, "version": "A", "test": "S1", "collection": "_largest_order",
                         "count": big["_id"], "data_mb": round(big["s"] / 2**20, 6),
                         "avg_doc_bytes": big["s"],
                         "pct_of_16MB_limit": round(100 * big["s"] / (16 * 2**20), 5)})
            full[db.name]["largest_order"] = {"_id": big["_id"], "bson_bytes": big["s"]}
    with open(os.path.join(B.RESULTS_DIR, f"storage_{tier_label(tier)}.json"), "w") as f:
        json.dump(full, f, indent=2, default=str)
    store.replace("storage", tier, ["S1"], rows)
    store.save()
    for r in rows:
        if r["collection"] == "_database_total":
            print(f"  {r['version']} total: data {r['data_mb']} MB, storage {r['storage_mb']} MB, index {r['index_mb']} MB")


# ====================================================================== AC1
def create_views(client):
    for tier in config.TIERS:
        for v in ("A", "B"):
            db = client[config.db_name(v, tier)]
            if B.VIEW_NAME in db.list_collection_names():
                db.drop_collection(B.VIEW_NAME)
            if v == "A":
                pipe = [{"$project": {"customer.phone": 0, "customer.address": 0}}]
            else:
                pipe = pipe_b_full({})[1:]
                pipe[0] = {"$lookup": {"from": "customers", "localField": "customer_id", "foreignField": "_id",
                                       "as": "customer", "pipeline": [{"$project": {"phone": 0, "address": 0}}]}}
            db.command("create", B.VIEW_NAME, viewOn="orders", pipeline=pipe)
            print(f"  created {db.name}.{B.VIEW_NAME}")


def _user_client(user, pw):
    base = B.MONGO_URI.split("@")[-1].split("//")[-1]
    host, _, q = base.partition("?")
    q = "&".join(p for p in q.split("&") if p and not p.startswith("authSource"))
    from urllib.parse import quote_plus
    return MongoClient(f"mongodb://{quote_plus(user)}:{quote_plus(pw)}@{host}?{q}&authSource={B.AC_AUTH_SOURCE}",
                       serverSelectionTimeoutMS=5000)


def test_AC1(run, tier):
    if not (B.AC_READ_USER and B.AC_VIEW_USER):
        print("  AC1 skipped: set AC_READ_USER/AC_READ_PW/AC_VIEW_USER/AC_VIEW_PW (see README)")
        return
    rc, vc = _user_client(B.AC_READ_USER, B.AC_READ_PW), _user_client(B.AC_VIEW_USER, B.AC_VIEW_PW)
    _, _, no = config.tier_counts(tier)
    allk = ids_for(tier, "AC1", list(range(1, no + 1)), B.WARMUP_RUNS + B.TRIALS * B.OPS_PER_TRIAL)
    warm, keys = allk[:B.WARMUP_RUNS], [allk[B.WARMUP_RUNS + t * B.OPS_PER_TRIAL:
                                             B.WARMUP_RUNS + (t + 1) * B.OPS_PER_TRIAL] for t in range(B.TRIALS)]
    ac_rows = []

    def base_read(v, k, client):
        db = client[config.db_name(v, tier)]
        if v == "A":
            return db.orders.find_one({"_id": k})
        r = list(db.orders.aggregate(pipe_b_full({"_id": k})))
        return r[0] if r else None

    def view_read(v, k, client):
        return client[config.db_name(v, tier)][B.VIEW_NAME].find_one({"_id": k})

    def attempt(fn):
        try:
            doc = fn()
            return ("allowed", doc) if doc else ("allowed (empty)", None)
        except OperationFailure as e:
            return (f"denied ({e.code})", None)

    def visible(doc):
        c = (doc or {}).get("customer") or {}
        return ("yes" if "phone" in c else "no"), ("yes" if "address" in c else "no")

    k0 = keys[0][0]
    for v in ("A", "B"):
        for user, client in (("read_role", rc), ("view_only", vc)):
            for target, fn in (("orders (base query)", lambda: base_read(v, k0, client)),
                               (B.VIEW_NAME, lambda: view_read(v, k0, client))):
                status, doc = attempt(fn)
                ph, ad = visible(doc)
                ac_rows.append({"tier": tier, "version": v, "test": "AC1", "user": user, "target": target,
                                "access": status, "phone_visible": ph if doc else "-",
                                "address_visible": ad if doc else "-"})
    # Timed: base query as read-role user vs view as view-only user (extra latency of the view)
    ops = {}
    for v in ("A", "B"):
        def op(k, *_, v=v):
            out = []
            t0 = time.perf_counter()
            base_read(v, k, rc)
            out.append(("AC1_base", now_ms(t0), None))
            t0 = time.perf_counter()
            view_read(v, k, vc)
            out.append(("AC1_view", now_ms(t0), None))
            return out
        ops[v] = op
    view_ok = all(r["access"] == "allowed" for r in ac_rows if r["user"] == "view_only" and r["target"] == B.VIEW_NAME)
    if view_ok:
        run.run(tier, "AC1", ops, keys, warm, {"A": lambda: None, "B": lambda: None})
    else:
        print("  AC1: view-only user cannot read the view - latency part skipped; see access_control.csv")
    run.s.replace("ac", tier, ["AC1"], ac_rows)
    run.s.save()
    for r in ac_rows:
        print(f"  {r['version']} {r['user']:<10} {r['target']:<20} {r['access']:<14} phone {r['phone_visible']} address {r['address_visible']}")


# ====================================================================== main
def environment(client):
    info = {"captured": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        bi, hi = client.admin.command("buildInfo"), client.admin.command("hostInfo")
        ss = client.admin.command("serverStatus")
        info.update(mongodb_version=bi.get("version"), host_os=hi.get("os", {}).get("name"),
                    host_os_version=hi.get("os", {}).get("version"),
                    cpu_cores=hi.get("system", {}).get("numCores"), cpu_arch=hi.get("system", {}).get("cpuArch"),
                    mem_mb=hi.get("system", {}).get("memSizeMB"),
                    storage_engine=ss.get("storageEngine", {}).get("name"),
                    wiredtiger_cache_bytes=ss.get("wiredTiger", {}).get("cache", {}).get("maximum bytes configured"),
                    replica_set=client.admin.command("hello").get("setName"))
    except OperationFailure as e:
        info["server_info_error"] = str(e)
    try:
        import psutil
        info["client_ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
        info["on_battery"] = (not psutil.sensors_battery().power_plugged) if psutil.sensors_battery() else None
    except Exception:
        pass
    info.update(client_platform=platform.platform(), cpu=platform.processor(), python=sys.version.split()[0],
                pymongo=pymongo.version, run_rules={k: getattr(B, k) for k in (
                    "WARMUP_RUNS", "TRIALS", "OPS_PER_TRIAL", "ID_SEED", "BULK_BATCH", "RERUN_CV_PCT")})
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiers", nargs="*", type=int, default=config.TIERS)
    ap.add_argument("--tests", nargs="*", default=DEFAULT_TESTS, choices=ALL_TESTS)
    ap.add_argument("--create-views", action="store_true")
    args = ap.parse_args()

    client = MongoClient(B.MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    if args.create_views:
        create_views(client)
        return
    store = Store()
    env = environment(client)
    with open(os.path.join(B.RESULTS_DIR, "environment.json"), "w") as f:
        json.dump(env, f, indent=2, default=str)
    print(json.dumps({k: env.get(k) for k in ("mongodb_version", "host_os", "cpu", "mem_mb", "python", "pymongo",
                                              "replica_set", "on_battery")}, default=str))
    if env.get("on_battery"):
        print("WARNING (rule 11): laptop is on battery - plug it in.")
    if env.get("python", "").rsplit(".", 1)[0] != "3.12":
        print("WARNING: report states Python 3.12.10; this is", env.get("python"))
    run = Runner(client, store)
    for tier in args.tiers:
        print(f"\n=== tier {tier:,} ({tier_label(tier)}) ===")
        preflight(client, tier)
        if not validate(client, tier, store):
            raise SystemExit("Rule 8 failed: A and B differ - see results/validation.csv. Reload the data.")
        for test in args.tests:
            t0 = time.perf_counter()
            print(f" {test} ...")
            if test in ("R1", "R2"):
                test_R(run, tier, test)
            elif test == "W1":
                test_W1(run, tier)
            elif test == "T1":
                test_T1(run, tier)
            elif test in ("U1", "U2"):
                test_U(run, tier, test)
            elif test == "S1":
                test_S1(client, tier, store)
            elif test == "AC1":
                test_AC1(run, tier)
            print(f"  ({time.perf_counter() - t0:.0f}s)")
        preflight(client, tier)  # confirms test documents are gone
    print("\nDone. Results in", B.RESULTS_DIR, "\nNext: python make_report.py")


if __name__ == "__main__":
    main()
