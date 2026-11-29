# Admissions Funnel Data Product

An end-to-end data product for a training academy's admissions funnel and its link to revenue.
It takes four messy source extracts (leads, applications, payments, campaign spend) and two
reference tables, cleans and validates them in a tested Python pipeline, loads a PostgreSQL star
schema, and serves a Flask + Plotly Dash dashboard.

The dashboard answers four questions:

1. How many leads, applications, admissions and paying students are there per intake, program and
   channel, and what is the conversion rate at each step?
2. What is the cost per lead and cost per enrolled student by channel?
3. What is collected revenue versus outstanding fees per intake, in KES?
4. How long does a lead take to move from first contact to application to first payment?

All data in `data/raw/` is synthetic. See [`data/raw/README_data.md`](data/raw/README_data.md).

> Status: in progress. The build plan is tracked in [`TODO.md`](TODO.md).

## Setup and run

Requirements: Python 3.12+, GNU Make, Docker with the Compose plugin.

```bash
git clone https://github.com/thesimonk/e2e-data-product.git
cd e2e-data-product
cp .env.example .env      # then edit the values
make setup                # create .venv and install the package with dev tools
make test                 # run the test suite
```

Run `make help` to list every command. Starting the full stack with Docker Compose is added in TODO 11.2.

## Testing

```bash
make test-db       # start a throwaway PostgreSQL on port 55432 (needs Docker)
make test          # all tests; database tests are skipped if no database is running
make test-db-down  # stop it
make lint          # ruff lint and format checks
```

Integration tests create their own temporary database and drop it afterwards. Point them at a
different server with `TEST_DATABASE_URL`.

## Architecture

_To be written (TODO 13.4)._

## Design decisions

See [`docs/decisions.md`](docs/decisions.md) for each choice, the reasoning and the alternatives
rejected. A summary will be added here (TODO 13.4).

## Data cleaning rules

Every rule lives in `src/funnel_etl/clean.py`, `mapping.py`, `transform.py` or `identity.py`,
with name mappings in `config/pipeline.yaml`. Rows are never dropped silently: a row that
cannot be repaired goes to `ops.rejects` with a reason code and the row exactly as delivered.
Counts are from the delivered extracts (as-of date 2026-11-20); the full evidence is in
[`docs/data_profile.md`](docs/data_profile.md).

### Values that are repaired

| Field | Rule | Rows affected |
| --- | --- | --- |
| Email | Trim, lower-case, remove a `+tag` from the name part (`ann+ads@x` is `ann@x`). Tags seen: +ads, +fb, +web, +promo | 5,298 lead emails were not already trimmed and lower-case; 587 leads, 187 applications, 129 payments had a tag |
| Phone | Convert every format to E.164 `+2547...` / `+2541...` (`0712 345 678`, `254712345678`, `0703-676-050`, `+254 700 637171`) | 20,000 leads, 6 formats; an unreadable phone becomes blank, not a reject |
| Dates | Accept `YYYY-MM-DD`, `DD/MM/YYYY`, `DD-MM-YYYY`, `D Mon YYYY`. Day comes first, except `NN-NN-YYYY` where the second number is above 12, which can only be month first | 1,055 lead, 313 applied and 300 decision dates were not ISO |
| Names | Single spaces, title case | 1,181 all upper or lower case; 407 with stray spaces |
| Program | 17 spellings (`SE`, `DS`, `CYBER`, `UX Design`, ...) map to 4 programs. The 2026-03-01 rename of Software Engineering to Full-Stack Software Engineering is a Type 2 dimension: each record keeps the name in use at the time, reports group both names as one program | 421 applications made under the old name |
| Channel | 20 lead source spellings (`FB`, `facebook`, `Facebook Ads`, `IG`, `Tik Tok`, ...) map to 9 channels; 5 are paid | 20,000 leads |
| Campaign | Three lead formats (`facebook-data-science-2026-05`, `FB_Jan_DS`, `Facebook January - Data Science`) map to the campaigns.csv name `Facebook - Data Science`. Six offline campaigns keep their name. Blank and `N/A` become Unattributed | 13,944 matched, 6,056 Unattributed, 0 unrecognised |
| Status | Trim and title case to Applied, Admitted, Enrolled, Rejected, Withdrawn | 20 spellings |
| Currency | Upper-case. USD converts to KES at the rate in `config/pipeline.yaml` (1 USD = 129 KES); each row stores the rate it used | 1,504 USD payment rows |
| Campaign spend | Read the amount from text (`Ksh 50,500`, `KSh. 21,000`, `$405`, `USD 340`). A blank currency column takes the currency from the text | 84 blank currencies filled (71 KES, 13 USD) |
| Refunds | Kept as negative amounts and flagged `is_refund`. They reduce collected revenue and never count as a payment | 359 refunds |
| Impossible dates | An applied date after the as-of date, or a decision date in the future or before the applied date, is blanked and the reason kept in `applied_date_issue` / `decision_date_issue`. The application and its payments stay | 20 applied dates (a year typo, e.g. 2027 for 2026) |

### Linking records to people

A person is identified by normalised email, and by normalised phone only when no email is known
(`src/funnel_etl/identity.py`):

1. A lead with no email takes the email of an application linked to it by `lead_id`.
2. A lead still without email joins the one person who owns its phone. A phone shared by
   several people is not enough to merge.
3. An application belongs to its lead's person, or to its own email if the lead is unknown.
4. A payment belongs to its application; if the application id is blank or unknown, to the
   single application with the same email.

Result: 18,640 people. 1,470 emails appear on more than one lead (3,006 lead rows); all lead
rows are kept and queries pick the most recently updated one. 169 of the 400 email-less leads
were linked to an email. 240 applications have no matching lead and are kept and flagged
(`is_lead_matched = false`).

### Reject reason codes

| Code | Meaning | Rows in the delivered data |
| --- | --- | --- |
| `DUPLICATE_ROW` | Same key as an earlier row and identical once cleaned (e.g. differs only in letter case). The first row is kept | 284 payments |
| `DUPLICATE_KEY` | Same key as an earlier row but different values. The first row is kept; this one needs a look | 0 |
| `UNKNOWN_STUDENT` | Payment whose application id is blank or unknown and whose email matches no single application | 180 payments |
| `MISSING_VALUE` | A required field is blank | 0 |
| `NO_CONTACT` | No usable email or phone, so the person cannot be identified | 0 |
| `INVALID_EMAIL` | Email is not a valid address | 0 |
| `BAD_DATE` | Date in an unknown format or not a real date | 0 |
| `FUTURE_DATE` | Lead created, payment made or spend month after the as-of date | 0 |
| `UNKNOWN_PROGRAM` | Program spelling not in `config/pipeline.yaml` | 0 |
| `UNKNOWN_CHANNEL` | Lead source not in `config/pipeline.yaml` | 0 |
| `INVALID_STATUS` | Application status not one of the five accepted values | 0 |
| `INVALID_INTAKE` | Intake code not `YYYY-MM` or not in `intakes.csv` | 0 |
| `BAD_AMOUNT` | Amount is not a number, a payment is not positive or a refund is not negative | 0 |
| `INVALID_TYPE` | Payment type is not `payment` or `refund` | 0 |
| `UNKNOWN_CURRENCY` | No exchange rate for the currency | 0 |
| `CURRENCY_CONFLICT` | Spend currency column disagrees with the currency in the spend text | 0 |
| `UNKNOWN_CAMPAIGN` | Spend row for a campaign that is not a known paid campaign | 0 |
| `CHANNEL_MISMATCH` | Spend row whose channel does not match its campaign | 0 |

Codes with zero rows are still enforced; they protect future deliveries. To accept a new
spelling, add it to `config/pipeline.yaml` and re-run: previously rejected rows are picked up.

### Left as they are

- **Missing campaign months.** 15 campaign-months have no spend row. They are not filled with
  zero, because zero would claim the campaign was free; the gap is reported as a data-quality
  warning instead.
- **Rows removed from a later delivery** are not deleted from the warehouse: a delivery may
  contain only new or changed rows.

## Orchestration

**Choice: Prefect** ([`src/funnel_etl/flow.py`](src/funnel_etl/flow.py)). The pipeline is one
Python function, so a Prefect flow wraps it in a few lines and adds a schedule, retries and a run
history UI, all in a single small process. Airflow would need a scheduler, webserver and metadata
database for one weekly job; plain cron would leave retries and run history to be hand-written.

| | |
| --- | --- |
| **Schedule** | Mondays 06:00 Nairobi time, ready before the weekly leadership review (`python -m funnel_etl.flow` serves it). Without Prefect, the same run works from cron: `0 6 * * 1 funnel-etl run --trigger schedule`. |
| **Retries** | Up to 3 attempts, waiting 2 then 10 minutes. Only failures a retry can fix are retried, such as the database being unreachable or a file still being copied. A critical data-quality failure or a wrong file header fails at once: a retry would fail the same way. |
| **Atomic runs** | Each attempt runs in one database transaction. A failed attempt leaves nothing behind; the dashboard keeps the last good load. |

**How a failure surfaces**

1. **Alert:** one message when the last attempt fails, to Slack (`SLACK_WEBHOOK_URL`) and/or email
   (`SMTP_HOST`, `ALERT_EMAIL_TO`). With neither set, the alert is written to the log as an
   `ALERT` line. The message says what failed and that the dashboard still shows the last good load.
2. **Status table:** every run is a row in `ops.pipeline_run` (status, timings, row counts per
   step, error), and every check a row in `ops.dq_result`. The dashboard reads these to show
   "data last refreshed" and the latest run status on every page.
3. **Exit code:** `funnel-etl run` exits with 1 on failure, for cron or any other scheduler.

**Backfilling 12 months of history safely.** Run the backfill against a copy of the warehouse
first, never straight into the one the dashboard reads. Deliver one extract per month, oldest
first, each as its own run with `--trigger backfill` and `AS_OF_DATE` set to that month's last
day, so the future-date and freshness checks judge each month by its own calendar. Order matters:
when the same key appears in several deliveries, the newest one wins, and running months in order
makes "newest" mean "latest month". Each month is one transaction, so a bad month fails alone,
lands in `ops.rejects` and `ops.dq_result`, and can be fixed and re-run without touching the
others. Re-running a month is safe because loads are idempotent. When all 12 months are in,
compare monthly totals (leads, applications, net revenue) against Finance and Admissions figures,
then point the dashboard at the backfilled warehouse.

## Release and rollback

One Docker image runs the pipeline, the scheduler and the dashboard, so what was tested is
exactly what runs. Environments differ only in their `.env` (in production, values come from a
secret manager, never from Git).

**Promoting a change: dev, then staging, then production**

1. **Dev:** work on a branch, run `make test` and `make up` locally. Open a pull request; CI runs
   lint, the full test suite against PostgreSQL and a Docker build.
2. **Merge to main:** CI builds the image once and tags it with the commit SHA (pushed to a
   registry such as GitHub Container Registry; not set up in this repo).
3. **Staging:** deploy that SHA. The `migrate` step applies the DDL, then a pipeline run loads the
   latest extracts. Check the run is green in `ops.pipeline_run` and `ops.dq_result`, and compare
   headline numbers (leads, applications, net revenue per intake) with production. Any
   difference must be explained by the change.
4. **Production:** deploy the *same* image (same SHA, not a rebuild) after sign-off, at a quiet
   time (not Monday morning). Tag the commit as a release, e.g. `v1.4.0`.

**Database changes** are written to be safe in both directions where possible: add before
removing (new columns and tables first, code that uses them next, old ones dropped in a later
release). The DDL files are idempotent, so applying them twice is harmless. A change that is not
additive gets its own numbered file and a backup (`pg_dump`) is taken just before `migrate` runs.

**Rolling back**

- **Code or dashboard problem:** redeploy the previous image tag. With additive database
  changes the old code still works against the new schema, so nothing else is needed.
- **Bad numbers after a load:** the raw layer keeps every delivered file, so re-running the
  pipeline at the previous version rebuilds the warehouse and marts from the same files. A
  critical data-quality failure already rolls a run back by itself.
- **Broken schema migration:** restore the backup taken before `migrate`, then redeploy the
  previous image.

## Known limitations and next steps

_To be written (TODO 13.5)._

## Use of AI tools

_To be written (TODO 13.6)._

## Repository layout

```
config/          pipeline settings (sources, exchange rates, thresholds)
data/raw/        source extracts as delivered (synthetic)
docs/            design and stakeholder documents
scripts/         one-off tools (data profiling)
sql/ddl/         warehouse DDL, applied in file-name order
sql/queries/     the five analytical queries (definitions in each file)
sql/perf/        volume generator for the 1M-row performance test
src/funnel_etl/  pipeline package
src/funnel_app/  dashboard (Flask + Dash)
tests/           unit and integration tests
tests/fixtures/  small hand-written extracts with every known data problem
```
