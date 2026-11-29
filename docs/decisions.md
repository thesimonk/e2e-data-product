# Design decisions

A running log of the main technical choices, why they were made, and what was rejected.

## D1. Core stack

**Choice:** PostgreSQL 16, Python 3.12, pandas, SQLAlchemy with psycopg, Flask with Plotly Dash, pytest, ruff.

**Why:**
- PostgreSQL supports everything the warehouse needs in one engine: foreign keys, check constraints, `EXPLAIN ANALYZE`, materialised views, partitioning, roles and row-level security.
- pandas is enough for a few tens of thousands of source rows and keeps the cleaning rules easy to unit test.
- Data-quality checks are plain SQL run by a small in-house runner (see D6), so no extra validation library is needed.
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

## D3. Exchange rates

**Choice:** one static rate, 1 USD = 129 KES (the reference rate given with the data), stored in
`config/pipeline.yaml` and loaded into `dw.ref_fx_rate` with a `valid_from` date.

**Why:** a single documented rate keeps every KES figure reproducible and easy to reconcile with
Finance. Each fact row stores the rate it used, so a figure can always be explained.

**Rejected:** daily market rates. They need an external feed (this project uses only the data
provided) and would make the same payment show a different KES value depending on the day.
The table is effective-dated, so monthly rates can be added later without code changes.

## D4. Logging

**Choice:** Python's standard `logging` with a small JSON formatter. Every line carries the
`run_id`; each step logs rows in, rows out and rows rejected.

**Rejected:** structlog. It is good, but the standard library covers what is needed here with
one less dependency.

## D5. Impossible dates on applications

**Choice:** keep the application and blank only the impossible date, recording why in
`applied_date_issue` or `decision_date_issue` (FUTURE or BEFORE_APPLIED).

**Why:** 20 applications have an applied date about a year after the as-of date (for example
applied 2027-01-03, decided 2026-01-27), almost certainly a year typo. Ten are Enrolled and
they carry 35 payments worth about KES 1.86M. The status and payments are trustworthy; only the
timing is not. Keeping them keeps the funnel and revenue complete, and the flag keeps the
problem visible. These rows are left out of time-to-convert figures.

**Rejected:**
- Quarantining the whole application: its payments would be quarantined too, understating
  revenue until the source is fixed.
- Correcting the year automatically: it fits 19 of the 20, but the pipeline would be inventing a
  value that nobody entered.

## D6. Data-quality checks

**Choice:** a small in-house check runner (`src/funnel_etl/quality.py`). Each check is one SQL
query that returns a number, with a limit and a severity. Results go to `ops.dq_result` on
every run. Critical failures roll the whole run back and send an alert; warnings are recorded
for the dashboard only.

**Why:** row-level validation already happens in the transform step (every rule rejects with a
reason code), so what is left are table-level checks: keys, relationships, accepted values,
row-count reconciliation and freshness. These are short SQL queries. Rolling back on a critical
failure means a bad delivery never reaches the dashboard, which keeps showing the last good load.
Known, accepted issues (missing campaign months) are warnings so alerts stay meaningful.

**Rejected:**
- Great Expectations: heavy to set up and explain for about 50 checks.
- pandera: validates dataframes, which the transform rules already do row by row.
- dbt tests: would need dbt for the models too (see D1).

## D7. Metric definitions

The SQL in `sql/queries/` is the source of truth; each file starts with its definitions.

| Metric | Definition | Why |
| --- | --- | --- |
| Leads | People with a lead for the intake and program; someone interested in two intakes counts in each, so totals are the sum of the rows | 1,470 people have more than one lead record, so records would inflate the funnel. Counting distinct people overall (18,400) instead of per row (19,311) made totals disagree with the rows and could not be pre-aggregated: 3.1 s per load at 1M leads |
| Admitted | Admitted, Enrolled or Withdrawn | All three were offered a place |
| Paid | Payments minus refunds above zero | A fully refunded student is not a paying student |
| Channel of a student | Channel of the application's own lead, else of the person's first lead | The lead the application came from is the best evidence of what brought them in |
| Expected fees | Fee for every Enrolled application, at the fee for the program name the student applied under | The payments show students pay the price in force when they applied: all 119 March-intake students who applied before the 2026-03-01 rename paid the old 200,000 KES |
| Outstanding | Fee minus net paid per Enrolled application; under 5 KES counts as paid | USD instalments converted at 129 KES leave rounding differences of up to 1.14 KES; real shortfalls start near 10,000 KES |
| Collected | All payments minus all refunds, split into Enrolled and kept-from-withdrawals | Withdrawn students' unrefunded payments are real revenue, but they are not fees "expected" from anyone |
| Rolling 3-month cost | Spend over three months divided by leads (or enrolled) over the same months | A ratio of sums, so one quiet month does not swing the figure |

**Rejected:**
- Expected fees at the fee in effect on the intake start date. Tried first; it showed 1.19M KES
  "outstanding" for the March 2026 intake that nobody owes.
- Counting Admitted (unpaid) students in expected fees. They have not committed; including them
  would make outstanding mostly people who never enrolled.
