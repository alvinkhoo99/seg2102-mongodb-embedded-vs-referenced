# Embedded vs Referenced Schemas in MongoDB 9.0

SEG2102 Database Management Systems, group final assessment (Sunway University, Sept 2026).

This repository holds the code, sample data and raw results for our study comparing two MongoDB schema designs for an e-commerce order system:

- **Version A (embedded):** each order document stores a copy of the customer and of every product it contains.
- **Version B (referenced):** orders and order details sit in separate collections and point to customers and products by ID, so a full order is rebuilt with `$lookup`.

Both versions hold exactly the same generated data and use matching indexes. We measured them at 10,000, 50,000 and 250,000 orders on read latency, write throughput, update cost and stale copies, transaction overhead, storage, and role-based access control (RBAC).

## Headline results (250,000 orders)

| Measure | Version A (embedded) | Version B (referenced) |
| --- | --- | --- |
| Fetch one full order (mean) | 0.260 ms | 0.785 ms |
| Customer order history (mean) | 0.383 ms | 2.138 ms |
| Bulk insert throughput | 7,206 orders/s | 3,396 orders/s |
| Data size | 178.1 MB | 90.2 MB |
| Index size | 16.6 MB | 43.4 MB |

Full figures are in `results/` and the charts in `figures/`. The discussion is in Section IV of the report.

## Repository contents

| Path | What it is |
| --- | --- |
| `config.py` | Shared settings: connection string, dataset tiers, seed, entity ratios |
| `generate_data.py` | Builds the synthetic dataset (Python + Faker, fixed seed 42) as JSON Lines files |
| `load_data.py` | Loads a tier into MongoDB as Version A, Version B, or both, and creates the indexes |
| `bench.py`, `bench_config.py` | All benchmark tests (R1, R2, W1, U1, U2, T1, S1, AC1) and their run settings |
| `run_all.py`, `make_report.py` | Run every test, then build the result tables and charts |
| `run_ac1.py` | Access control test: switches on authorization, creates two RBAC users and a masked view |
| `*.bat` | Windows helpers for setup, starting MongoDB, running the benchmark and the storage and RBAC tests |
| `README_BENCHMARK.md` | Detailed guide to the benchmark scripts and output files |
| `data/10000/` | The 10,000-order tier as a sample (customers, products, orders, order_details) |
| `results/` | Raw timings, summaries, storage, integrity, validation, query plan and RBAC results |
| `figures/` | Charts used in the report |

## Dataset

The 50,000 and 250,000-order tiers are not stored here because their files exceed GitHub's upload size limit. The generator uses a fixed seed, so running it rebuilds all three tiers exactly:

```
python generate_data.py
```

| Tier | Customers | Products | Orders | Order details |
| --- | --- | --- | --- | --- |
| 10k | 2,000 | 200 | 10,000 | 30,084 |
| 50k | 10,000 | 1,000 | 50,000 | 149,644 |
| 250k | 50,000 | 5,000 | 250,000 | 750,561 |

## Test environment

- AMD Ryzen 7 7800X3D (8 cores, 16 threads), 32 GB RAM, Kingston NV3 2 TB NVMe SSD
- Windows 11 (build 26300)
- MongoDB Community Server 9.0.9, WiredTiger, single-node replica set `rs0` (needed for multi-document transactions)
- Python 3.13.2, PyMongo 4.20.3, Faker 40.75.0

## How to reproduce

1. Install MongoDB 9.0.9 and Python 3.12 or newer.
2. Install the packages: `pip install -r requirements.txt`
3. Run `setup_and_import.bat` once. It starts MongoDB as replica set `rs0`, generates the data and loads all six databases.
4. Later sessions: run `start_mongodb.bat` and keep its window open.
5. Run `run_benchmark.bat` for all tests, `fix_storage.bat` for clean storage figures, and `run_ac1.bat` for the access control test.

Each test runs 10 untimed warm-up operations, then 5 trials of 100 timed operations, and reports the mean and 95th percentile. See `README_BENCHMARK.md` for the full run rules and output formats.

`run_ac1.py` creates a keyfile and local test passwords when it runs. They are excluded by `.gitignore` and must not be committed.
