# SEG2102 – Member 3: Benchmarks (R1, R2, W1, U1, U2, T1, S1, AC1)

MongoDB embedded (Version A) vs referenced (Version B) schema for e-commerce orders, tested at 10k, 50k and 250k orders.
The final results in `results/` and `figures/` were produced on Windows 11 with MongoDB 9.0.9 (single-node replica set `rs0`),
Python 3.13.2 and pymongo 4.20.3; the exact machine details are in `results/environment.json`.

Member 2's files (`config.py`, `generate_data.py`, `load_data.py`) are used unchanged. Member 3 added the files below.

## Files

| File | Purpose |
|---|---|
| `setup_and_import.bat` | First time only: installs packages, starts MongoDB as `rs0`, generates the data and imports the six databases |
| `start_mongodb.bat` | Starts MongoDB as `rs0` (keep its window open) |
| `init_replica_set.py`, `verify_import.py` | Helpers used by `setup_and_import.bat` |
| `bench_config.py`, `bench.py` | Benchmark settings and all tests (R1, R2, W1, U1, U2, T1, S1, AC1) |
| `run_benchmark.bat` / `run_all.py` | Runs every test at every tier, then builds Section IV; output is also written to `results/run_log.txt` |
| `fix_storage.bat` | Reloads each tier and measures S1 on freshly loaded data |
| `run_ac1.bat` / `run_ac1.py` | AC1: switches logins on, creates two RBAC users, runs the test, switches logins off again |
| `make_report.py` | Builds the Section IV tables and the four figures from `results/` |
| `requirements.txt` | Python packages (pymongo, Faker, pandas, matplotlib, python-docx, psutil) |

## How to reproduce (Windows)

1. Install MongoDB 9.0.9 (stop the "MongoDB Server" Windows service so port 27017 is free) and Python 3.12 or newer.
2. Double-click `setup_and_import.bat` (first time only, takes several minutes).
3. Later sessions: double-click `start_mongodb.bat` and keep the window open.
4. Double-click `run_benchmark.bat` to run all tests, or run one test, for example:
   `python bench.py --tiers 10000 --tests U1`
   (rerunning one test replaces only that test's rows in `results/`).
5. Double-click `fix_storage.bat` for clean storage figures, and `run_ac1.bat` for the access-control test.

`run_ac1.py` creates `mongo-keyfile` and `ac1_credentials.json` (random local test passwords) in this folder. They are listed in
`.gitignore` and must not be committed. Anyone rerunning AC1 gets new ones automatically.

## Outputs in `results/`

| File | Contents |
|---|---|
| `raw_timings.csv` | One row per timed operation (tier, version, test, trial, op_no, latency_ms, docs_examined) |
| `summary.csv` | Per tier/version/test: mean, P95, median, five trial means, SD, CV, docs examined, W1 throughput |
| `update_integrity.csv` | U1/U2 per operation: documents modified and stale copies |
| `plan_checks.csv` | Index use for every read (any COLLSCAN is flagged) |
| `validation.csv` | Rule 8: 100 sampled orders per tier compared between Version A and Version B |
| `storage_summary.csv` | Data, storage and index MB, average and largest document size |
| `access_control.csv`, `ac1_log.txt` | AC1 results: which fields each user could read |
| `environment.json` | MongoDB, OS, CPU, RAM, Python and pymongo versions, run settings |
| `run_log.txt` | Console output of the benchmark run |

## Run rules (handover rules 1–11)

10 untimed warm-up operations; 5 trials × 100 timed operations per test; `time.perf_counter()`; IDs from a fixed seed
(`random.Random("42:<tier>:<test>")`) shared by A and B; A/B order alternates by trial; data restored after every trial;
`explain("executionStats")` run after the timed trials; a test is rerun automatically if the SD of the trial means exceeds 15% of their mean.
