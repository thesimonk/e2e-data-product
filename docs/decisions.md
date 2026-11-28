# Design decisions

A running log of the main technical choices, why they were made, and what was rejected.

## D1. Core stack

**Choice:** PostgreSQL 16, Python 3.12, pandas, SQLAlchemy with psycopg, pandera, Flask with Plotly Dash, pytest, ruff.

**Why:**
- PostgreSQL supports everything the warehouse needs in one engine: foreign keys, check constraints, `EXPLAIN ANALYZE`, materialised views, partitioning, roles and row-level security.
- pandas is enough for a few tens of thousands of source rows and keeps the cleaning rules easy to unit test.
- pandera validates dataframes in plain Python, so data-quality checks live next to the code they protect.
- Flask hosts Dash, which leaves room for authentication and other routes outside the dashboard.

**Rejected:**
- dbt for transforms: a strong option, but it adds a second tool to learn and explain. The SQL stays close to dbt style so it could move later.
- DuckDB: no server to run, but weak on roles and row-level security, and the deployment needs a real database service.

## D2. Orchestration

**Choice:** Prefect.

**Why:** Flows are plain Python functions, retries and backoff are declared on each task, and it runs in a single small container. It is enough for one weekly pipeline without the overhead of a full scheduler cluster.

**Rejected:**
- Airflow: widely used, but needs a webserver, scheduler and metadata database. Too heavy for one pipeline.
- Dagster: a good fit for asset-based warehouses, but less familiar to most teams.
- Cron: simplest option, but retries, run history and alerting would all be hand-written.
