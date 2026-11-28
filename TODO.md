# Admissions Funnel Data Product: Working To-Do List

Source of truth: the project brief (PDF, kept out of the repo) + `README_data.md`.
Exercise "today" = **2026-11-20**. FX reference = **1 USD = 129 KES**.

Legend: `[ ]` open, `[x]` done.

---

## Phase 0: Repository & environment setup

- [x] 0.1 Add `TODO.md` (this file) and `.gitignore` (Python, venv, `.env`, caches, logs, generated data, local DB files)
- [x] 0.2 Stack: PostgreSQL 16, Python 3.12, pandas, SQLAlchemy + psycopg, pandera, Flask + Dash, pytest, ruff (see `docs/decisions.md`)
- [x] 0.3 Orchestrator: Prefect (see `docs/decisions.md`)
- [x] 0.4 Environment: Docker Engine 29.1 + Compose 2.40 installed; local Python is 3.14, so 3.12 is pinned in Docker/CI (11.1, 11.5)
- [x] 0.5 `pyproject.toml` (package metadata, dependencies, ruff + pytest config); `src/` layout
- [x] 0.6 `Makefile` with `setup`, `lint`, `format`, `test`, `clean` (`up`, `down`, `pipeline`, `perf` added with the files they run)
- [x] 0.7 Copy provided CSVs + `README_data.md` into `data/raw/` (synthetic data; needed for clean-machine run). Brief PDF stays out of Git
- [x] 0.8 `.env.example` with every config variable (no secrets)
- [x] 0.9 README skeleton with every required heading (setup, architecture, decisions, data cleaning rules, orchestration, limitations, release & rollback)

## Phase 1: Data profiling (evidence for every cleaning rule)

- [x] 1.1 Profiling script `scripts/profile_data.py` -> `docs/data_profile.md` with counts per issue
- [x] 1.2 leads: 17 program spellings (`SE`, `DS`, `CYBER`, `UX Design`, trailing spaces...)
- [x] 1.3 leads: 20 `source` spellings (`FB`, `facebook`, `Facebook Ads`, `IG`, `LI`, `Tik Tok`...) -> channel map
- [x] 1.4 leads: campaign formats (slug `facebook-data-science-2026-05`, `FB_Jan_DS`, `Facebook January - Data Science`, `TT_Dec_UX`, blank, `N/A`, offline: Referral Program / Open Day / Career Fair / Expo / WhatsApp Broadcast)
- [x] 1.5 leads: date formats (ISO, `dd/mm/yyyy`, `dd-mm-yyyy`, `mm-dd-yyyy` when day>12, `1 Dec 2025`)
- [x] 1.6 leads: 400 blank emails, mixed-case emails, 1,387 emails duplicated, phone formats (`+254 7..`, `2547..`, `07..`, `0109 428 614`, dashes), name casing
- [x] 1.7 leads: check `updated_at < created_date`, invalid phones, email-less + phone-duplicate persons
- [x] 1.8 applications: status casing/trailing spaces (20 variants), 127 unknown `lead_id` + 113 blank, 20 future `applied_date`, non-ISO dates, program rename, email vs lead email mismatches
- [x] 1.9 applications: `decision_date < applied_date`, decision dates in future, intake values vs `intakes.csv`, status vs payments consistency (Enrolled without payment, payments on Rejected)
- [x] 1.10 payments: currency case (`kes`/`usd`), type case (`Payment`, `REFUND`), 284 duplicate `transaction_id`s (exact vs conflicting), 95 unknown `application_id` + 85 blank, refund sign check, amount outliers, future dates
- [x] 1.11 campaigns: spend text (`Ksh 50,500`, `KSh. 21,000`, `KES 16,000`, `$405`, `USD 340`, bare `15000`), 84 blank currency, currency/symbol conflicts, missing months per campaign
- [x] 1.12 reference: all CSVs have CRLF line endings; program rename `Software Engineering` -> `Full-Stack Software Engineering` on 2026-03-01; fee change 200k -> 210k

## Phase 2: Warehouse design (Task 1.1)

- [x] 2.1 Schemas: `raw` (as-landed), `staging` (typed/clean), `dw` (star), `ops` (runs, DQ results, rejects)
- [x] 2.2 Naming conventions: `dim_*`, `fct_*`, `ref_*`, `*_key` surrogate, `*_id` natural, `*_kes` money, `*_date_key`
- [x] 2.3 `dim_date` (generated range, e.g. 2024-01-01 to 2027-12-31; month, quarter, ISO week)
- [x] 2.4 `dim_person` (email-first, phone-fallback identity; PII columns isolated)
- [x] 2.5 `dim_program` as **SCD Type 2** (lineage id, name, `valid_from`, `valid_to`, `is_current`) for the 2026-03-01 rename
- [x] 2.6 `dim_campaign` (canonical name, channel, program target, paid vs organic; "Unattributed" member)
- [x] 2.7 Channel: attribute of `dim_campaign` + standalone `dim_channel` for leads with source but no campaign
- [x] 2.8 `dim_intake` (code, start date, next intake start)
- [x] 2.9 `fct_lead`: grain: one row per source lead record (duplicates kept, latest picked in queries by `updated_at`), with intake attribution (first intake starting >= 14 days after `created_date`)
- [x] 2.10 `fct_application`: grain: one row per application; status, applied/decision date keys, admitted/enrolled flags
- [x] 2.11 `fct_payment`: grain: one row per unique transaction; original amount, currency, FX rate, `amount_kes`, `is_refund`
- [x] 2.12 `fct_campaign_spend`: grain: one row per campaign per month; `spend_kes`
- [x] 2.13 Reference tables: `ref_fx_rate` (static, effective-dated), `ref_program_fee` (effective-dated)
- [x] 2.14 `ops.pipeline_run`, `ops.dq_result`, `ops.rejects` (source, row number, raw payload JSONB, reason code, run_id)
- [x] 2.15 DDL with PKs, FKs, NOT NULL, CHECK, UNIQUE, indexes; grain stated in `COMMENT ON TABLE` for every fact
- [x] 2.16 `docs/data_model.md`: Mermaid ER diagram, naming conventions, data dictionary, SCD2 rationale, identity rule, intake rule

## Phase 3: ETL package (Task 2.1)

- [ ] 3.1 Package `src/funnel_etl/` with `config`, `extract`, `transform`, `load`, `quality`, `alerts`, `log`, `settings`, `cli`
- [x] 3.2 Config outside code: `config/pipeline.yaml` (sources, FX, thresholds) + env vars via `settings.py`; no hard-coded paths/credentials
- [x] 3.3 Structured JSON logging: `run_id`, step, source, rows in/out/rejected
- [x] 3.4 Extract: land CSVs as text into `raw.*` with `run_id`, `source_file`, `file_sha256`, `row_number`, `loaded_at` (append-only)
- [x] 3.5 Transform: raw -> `staging.*` (typed, normalised), never in place
- [x] 3.6 Load: upsert (`INSERT ... ON CONFLICT DO UPDATE ... WHERE IS DISTINCT FROM`) into dims and facts; SCD2 merge for program; fails if a staged row cannot reach the warehouse
- [x] 3.7 Idempotency: same input twice -> identical warehouse state (raw keyed by file hash + row; upserts skip unchanged rows)
- [x] 3.8 Incremental: a file with only new/changed rows merges correctly (transform reads the newest delivered row per key across all files)
- [x] 3.9 CLI: `funnel-etl init-db`, `funnel-etl run [--trigger ...]`; exit code 1 on failure
- [x] 3.10 Record every run in `ops.pipeline_run` (start, end, status, row counts, error)

## Phase 4: Cleaning rules (Task 2.2)

- [x] 4.1 Email: trim + lowercase + strip `+tag` (+ads, +fb, +web, +promo) + format validation; invalid -> reject `INVALID_EMAIL`
- [x] 4.2 Phone: normalise to E.164 `+2547...` / `+2541...`; invalid -> null + flag
- [x] 4.3 Dates: multi-format, day-first rule, `MM-DD-YYYY` only when day>12; unparseable -> reject `BAD_DATE`
- [x] 4.4 Future dates (> 2026-11-20) -> reject `FUTURE_DATE`
- [x] 4.5 Program mapping: all variants -> canonical + lineage; ambiguous `SE`/`Software Eng` resolved by event date vs 2026-03-01
- [x] 4.6 Source -> channel mapping
- [x] 4.7 Lead campaign -> `campaigns.csv` campaign matching (slug / code / long form); blank & `N/A` -> Unattributed
- [x] 4.8 Status normalisation (trim + title case) against accepted set {Applied, Admitted, Enrolled, Rejected, Withdrawn}
- [x] 4.9 Name normalisation (title case)
- [x] 4.10 Person resolution: email first, phone fallback; link applications (lead_id -> else email) and payments (application_id -> else email)
- [x] 4.11 Lead de-dup by normalised email: all lead rows kept in `fct_lead`, one person per email; queries pick the latest by `updated_at` (Q5)
- [x] 4.12 Duplicates (all sources): identical after cleaning -> `DUPLICATE_ROW`; same key, other values -> `DUPLICATE_KEY`; first row kept
- [x] 4.13 Currency: uppercase; USD -> KES via `ref_fx_rate` (129, documented, versioned in repo)
- [x] 4.14 Campaign spend parsing: strip symbols/commas; infer currency from symbol when column blank; conflicts -> reject
- [x] 4.15 Refunds: normalise type; enforce negative sign; reduce collected revenue; never counted as paying students
- [x] 4.16 Orphans: applications without matching lead -> keep (person via email) + flag; payments for unknown students -> reject `UNKNOWN_STUDENT`
- [x] 4.17 Missing campaign months: no imputation; surfaced as a DQ warning and in user guide
- [x] 4.18 Lead intake attribution rule (first intake with `start_date >= created_date + 14 days`)
- [x] 4.19 Reason-code catalogue + `ops.rejects` writes for every rule
- [x] 4.20 README **Data cleaning rules** section (rule, why, count affected)

## Phase 5: Data-quality checks & alerting (Task 2.2)

- [x] 5.1 Framework: own SQL check runner (`quality.py`), results in `ops.dq_result`; row-level rules already in transform
- [x] 5.2 Not-null & uniqueness on keys
- [x] 5.3 Referential integrity facts -> dims
- [x] 5.4 Accepted values (statuses, payment type, currency, channel)
- [x] 5.5 Row-count reconciliation: source = loaded + rejected + deduplicated
- [x] 5.6 Freshness check (newest lead, application and payment within 14 days of the as-of date; critical)
- [x] 5.7 Severity (critical / warning); results persisted to `ops.dq_result`
- [x] 5.8 Critical failure -> run marked failed, non-zero exit, alert sent
- [x] 5.9 Alerts: Slack webhook (logged stub when URL unset) + optional SMTP email

## Phase 6: Analytical SQL (Task 1.2)

- [x] 6.1 Metric definitions (docs/decisions.md D7): admitted = Admitted+Enrolled+Withdrawn; paid = net payments > 0; expected fee = fee for the name applied under
- [x] 6.2 Q1 Funnel by intake & program (leads -> applications -> admitted -> paid, step conversion rates)
- [x] 6.3 Q2 Cost per lead & per enrolled student by channel and month + 3-month rolling average
- [x] 6.4 Q3 Collected vs expected fees per intake, net of refunds, KES
- [x] 6.5 Q4 Days lead -> application -> first payment per person; median & p90 by program
- [x] 6.6 Q5 Duplicate leads by normalised email, keep latest via `ROW_NUMBER()`
- [x] 6.7 Queries stored in `sql/queries/*.sql` with CTEs/window functions + tested against fixture

## Phase 7: Performance (Task 1.3)

- [x] 7.1 Deterministic data generator to scale largest fact to >= 1M rows
- [x] 7.2 Time all five queries; pick the slowest
- [x] 7.3 `EXPLAIN (ANALYZE, BUFFERS)` before tuning
- [x] 7.4 Tune (index / partition / materialised view)
- [x] 7.5 `EXPLAIN (ANALYZE, BUFFERS)` after tuning
- [x] 7.6 `docs/performance.md`: both plans, 5-8 line explanation, trade-offs (write cost, storage, refresh strategy, staleness)

## Phase 8: Orchestration & monitoring (Task 2.3)

- [ ] 8.1 Flow definition with schedule (weekly Monday early morning EAT, matching the analyst's current cadence) and retry policy (e.g. 3 retries, exponential backoff)
- [ ] 8.2 3-4 line justification of orchestrator choice
- [ ] 8.3 Failure surfacing: Slack webhook stub + `ops.pipeline_run` status read by dashboard
- [ ] 8.4 Backfill-12-months paragraph (partitioned by month, idempotent, dry-run, staging swap)
- [ ] 8.5 README **Orchestration** section

## Phase 9: Tests (Task 2.4)

- [x] 9.1 pytest setup + small fixture CSVs seeding each edge case
- [ ] 9.2 Unit tests: email, phone, dates, program, channel, campaign match, spend parsing, FX, refunds, status, intake attribution, dedup
- [ ] 9.3 Integration test: full pipeline on fixture against Postgres, assert final tables
- [x] 9.4 Idempotency test (run twice -> same state)
- [x] 9.5 Incremental upsert test
- [x] 9.6 DQ critical-failure test (raises + alert called)
- [ ] 9.7 Analytical query tests (known answers on fixture)
- [ ] 9.8 Single documented test command (`make test`)

## Phase 10: BI app & dashboard (Part 3)

- [ ] 10.1 Flask app factory with Dash mounted on it (not standalone)
- [ ] 10.2 Data-access layer (all SQL in one module / `.sql` files; callbacks call functions only)
- [ ] 10.3 Shared filters (intake, program, date range) persisted across pages
- [ ] 10.4 Admissions funnel view (intake, program, channel)
- [ ] 10.5 Marketing efficiency view (CPL, cost per enrolled, monthly trend + rolling avg)
- [ ] 10.6 Revenue view (collected vs outstanding by intake, KES)
- [ ] 10.7 (Optional) Time-to-convert view for business question 4
- [ ] 10.8 "Data last refreshed" + latest pipeline status banner on every page
- [ ] 10.9 Caching + pre-aggregated materialised views; measure < 2 s per view on 1M rows
- [ ] 10.10 Empty, loading and no-data states
- [ ] 10.11 Chart standards: titles, labelled axes, KES units, sensible defaults, no decorative chart types
- [ ] 10.12 Basic auth + roles (finance vs admissions); revenue view restricted to finance; documented SSO hook
- [ ] 10.13 App tests (DAL + route smoke tests + auth/role test)
- [ ] 10.14 `docs/user_guide.md` (one page; metric definitions identical to SQL)

## Phase 11: Deployment (Task 4.1)

- [ ] 11.1 `Dockerfile` (slim, non-root, pinned deps)
- [ ] 11.2 `docker-compose.yml`: db + pipeline + web, healthchecks, one command (`docker compose up`)
- [ ] 11.3 DB bootstrap (DDL, roles, grants) on first start
- [ ] 11.4 Config via env vars only; `.env.example`; verify no secrets in Git
- [ ] 11.5 GitHub Actions: ruff lint, pytest (Postgres service), Docker build: every push
- [ ] 11.6 README **Release and rollback** section (dev -> staging -> prod, image tags, migrations, rollback)
- [ ] 11.7 Clean-machine verification: fresh clone -> README steps -> working dashboard

## Phase 12: Governance & cloud (Tasks 4.2, 4.3)

- [ ] 12.1 `docs/governance.md` Q1: Kenya Data Protection Act 2019 / ODPC principles -> minimisation, purpose limitation, retention, access control
- [ ] 12.2 Q2: keyed pseudonymisation (HMAC-SHA256 with secret key): trade-off on dedup, re-identification path with access log, SQL view example
- [ ] 12.3 Implement the pseudonymised analyst view + roles in DDL (concrete example backing Q2/Q3)
- [ ] 12.4 Q3: who sees finance data; DB grants/row-level security + app RBAC
- [ ] 12.5 Q4: DQ incident already on leadership dashboards: detect, first three actions, prevent recurrence
- [ ] 12.6 Q5: erasure request (~200 words): search, delete/anonymise/keep, block reload, proof of completion
- [ ] 12.7 `docs/cloud_design.md` (< 300 words): GCP services, rough monthly cost, what not to move yet

## Phase 13: Stakeholder communication & README (Part 5)

- [ ] 13.1 Run full pipeline; extract 2-3 real findings and caution numbers from the data
- [ ] 13.2 `docs/exec_summary.md` (half page, plain language, for Director of Admissions)
- [ ] 13.3 `docs/requirements_conflict.md` (150-250 words)
- [ ] 13.4 README: clean-machine setup & run, architecture diagram/data flow, design decisions + rejected alternatives
- [ ] 13.5 README: known limitations + next steps in priority order
- [ ] 13.6 README: AI-use note (how AI tools were used and how output was checked)
- [ ] 13.7 Word-count checks on all length-limited docs

## Phase 14: Submission

- [ ] 14.1 Final check against the PDF's submission list (every bullet ticked)
- [ ] 14.2 Grant reviewers read access (repo is currently **private**)
- [ ] 14.3 Demo prep: walk one stakeholder question from source data to chart
