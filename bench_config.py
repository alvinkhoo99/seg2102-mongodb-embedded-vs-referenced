"""Benchmark settings (Member 3). Connection, sizes and seed come from config.py.

Every value here matches the run rules in the handover and Section III-C.7/C.8.
Tell Member 2 before changing any of them, so that Section III stays correct.
"""
import os

import config

# Connection: config.MONGO_URI by default. Once logins are switched on (needed for
# AC1), set BENCH_MONGO_URI to an admin login, e.g.
#   mongodb://admin:<pw>@localhost:27017/?replicaSet=rs0&authSource=admin
MONGO_URI = os.environ.get("BENCH_MONGO_URI", config.MONGO_URI)

# Run rules
WARMUP_RUNS = 10          # rule 2: untimed warm-up runs
TRIALS = 5                # rule 3
OPS_PER_TRIAL = 100       # rule 3
ID_SEED = 42              # rule 5: random.Random(42), same IDs for A and B
VALIDATION_SAMPLE = 100   # rule 8
RERUN_CV_PCT = 15.0       # rule 10: rerun a test if SD of trial means > 15% of their mean
MAX_RERUNS = 2

# W1: each timed operation is one insert_many of this many new orders.
BULK_BATCH = 100

# New test documents use IDs above every loaded range (rule 7 deletes them again).
TEST_ID_START = 10_000_001

# AC1 - filled in by Member 2 once logins are on (environment variables keep
# passwords out of the code and out of the GitHub repository).
AC_READ_USER = os.environ.get("AC_READ_USER", "")      # built-in read role
AC_READ_PW = os.environ.get("AC_READ_PW", "")
AC_VIEW_USER = os.environ.get("AC_VIEW_USER", "")      # may only read the view
AC_VIEW_PW = os.environ.get("AC_VIEW_PW", "")
AC_AUTH_SOURCE = os.environ.get("AC_AUTH_SOURCE", "admin")
VIEW_NAME = "orders_masked"   # view without customer phone and address

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
FIGURES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")
