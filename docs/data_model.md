# Data model

## Layers

| Schema | Holds | Rules |
| --- | --- | --- |
| `raw` | Source extracts as delivered, every column as text, plus `run_id`, `source_file`, `file_sha256`, `source_row_number`, `loaded_at` | Append-only. Never edited. |
| `staging` | Typed, cleaned rows, one table per source | Rebuilt from `raw` on each run. |
| `dw` | Star schema: `dim_*` and `fct_*` tables | Merged (upsert) from `staging`. Read by queries and the dashboard. |
| `ops` | `pipeline_run`, `dq_result`, `rejects` | Written by the pipeline. `rejects` holds every row that failed a rule, with a reason code. |
| `analyst` | Pseudonymised views: `leads`, `applications`, `payments` (finance only) | No names, emails or phones; granted to the analyst roles in `sql/ddl/008_access.sql`. |
| `mart` | Materialised views: `application_outcome`, `channel_month`, `channel_month_program`, `lead_funnel_daily`, `payment_daily` | Refreshed at the end of every successful run. Pre-aggregated for the dashboard (see `docs/performance.md`). |

Keeping `raw` untouched means a cleaning rule can be fixed and the warehouse rebuilt without
asking for the files again, and any number on the dashboard can be traced to a file and row.

## Naming conventions

| Item | Convention | Example |
| --- | --- | --- |
| Tables, columns | `snake_case`, singular table names | `dim_person`, `applied_date` |
| Dimension tables | `dim_<entity>` | `dim_program` |
| Fact tables | `fct_<business process>` | `fct_payment` |
| Reference tables | `ref_<name>` | `ref_fx_rate` |
| Staging and raw tables | `<schema>.<source file name>` | `raw.leads`, `staging.leads` |
| Surrogate keys | `<entity>_key`, `bigint` identity | `person_key` |
| Natural (source) keys | `<entity>_id`, as in the source | `lead_id`, `transaction_id` |
| Date keys | `<role>_date_key`, `integer` `YYYYMMDD`, FK to `dim_date` | `applied_date_key` |
| Dates and timestamps | `<event>_date` (`date`), `<event>_at` (`timestamptz`) | `payment_date`, `loaded_at` |
| Money | `<measure>_kes` in KES, `numeric(14,2)`; original values keep the currency in a sibling column | `amount_kes`, `amount_original` + `currency` |
| Flags | `is_<condition>`, `boolean NOT NULL` | `is_refund` |
| Constraints | `pk_<table>`, `fk_<table>_<column>`, `uq_<table>_<columns>`, `ck_<table>_<rule>` | `fk_fct_payment_person_key` |
| Indexes | `ix_<table>_<columns>` | `ix_fct_lead_created_date_key` |

## ER diagram

Star schema in `dw`. DDL: [`sql/ddl/`](../sql/ddl/). Date foreign keys (`*_date_key`) all point
to `dim_date`; only one line per fact is drawn to keep the diagram readable.

```mermaid
erDiagram
    dim_person   ||--o{ fct_lead           : "has"
    dim_person   ||--o{ fct_application    : "submits"
    dim_person   ||--o{ fct_payment        : "pays"
    dim_program  ||--o{ fct_lead           : "interested in"
    dim_program  ||--o{ fct_application    : "applies to"
    dim_program  ||--o{ fct_payment        : "for"
    dim_program  ||--o{ ref_program_fee    : "priced by"
    dim_intake   |o--o{ fct_lead           : "attributed to"
    dim_intake   ||--o{ fct_application    : "for"
    dim_intake   ||--o{ fct_payment        : "for"
    dim_campaign ||--o{ fct_lead           : "generated"
    dim_campaign ||--o{ fct_campaign_spend : "spent on"
    dim_channel  ||--o{ fct_lead           : "came through"
    dim_channel  |o--o{ dim_campaign       : "runs"
    fct_application ||--o{ fct_payment     : "paid by"
    dim_date     ||--o{ fct_lead           : "created on"
    dim_date     ||--o{ fct_application    : "applied / decided on"
    dim_date     ||--o{ fct_payment        : "paid on"
    dim_date     ||--o{ fct_campaign_spend : "month"

    dim_person {
        bigint person_key PK
        text identity_key UK
        text email
        text phone
        text full_name
    }
    dim_program {
        bigint program_key PK
        text program_lineage
        text program_name
        date valid_from
        date valid_to
        boolean is_current
    }
    dim_intake {
        bigint intake_key PK
        text intake_code UK
        date start_date
        date next_start_date
    }
    dim_campaign {
        bigint campaign_key PK
        text campaign_name UK
        bigint channel_key FK
        text program_lineage
        boolean is_paid
    }
    dim_channel {
        bigint channel_key PK
        text channel_name UK
        boolean is_paid
    }
    dim_date {
        integer date_key PK
        date full_date UK
        date month_start
    }
    ref_program_fee {
        bigint program_key PK, FK
        date effective_from PK
        numeric fee_kes
    }
    fct_lead {
        text lead_id PK
        bigint person_key FK
        bigint program_key FK
        bigint campaign_key FK
        bigint channel_key FK
        bigint intake_key FK
        integer created_date_key FK
        timestamptz updated_at
    }
    fct_application {
        text application_id PK
        text lead_id
        bigint person_key FK
        bigint program_key FK
        bigint intake_key FK
        text status
        integer applied_date_key FK
        integer decision_date_key FK
        boolean is_admitted
        boolean is_enrolled
    }
    fct_payment {
        text transaction_id PK
        text application_id FK
        bigint person_key FK
        bigint program_key FK
        bigint intake_key FK
        integer payment_date_key FK
        numeric amount_original
        char currency
        numeric amount_kes
        boolean is_refund
    }
    fct_campaign_spend {
        bigint campaign_key PK, FK
        integer month_date_key PK, FK
        numeric spend_original
        char currency
        numeric spend_kes
    }
```

`ref_fx_rate` and the `ops` tables stand alone and are described in the dictionary below.

## Key modelling rules

**One fact table per business process.** Lead capture, application, payment and campaign spend
each have their own fact with the grain stated in a `COMMENT ON TABLE`:

| Fact | Grain |
| --- | --- |
| `fct_lead` | One row per lead record in the Salesforce export |
| `fct_application` | One row per application in the admissions tool |
| `fct_payment` | One row per unique finance transaction (refunds negative) |
| `fct_campaign_spend` | One row per paid campaign per calendar month |

**Person identity.** A person is identified by normalised email (trimmed, lower-case) and, when
there is no email, by normalised phone (`+254...`). `dim_person.identity_key` holds
`email:<email>` or `phone:<phone>`, and a check constraint enforces that rule. Duplicate lead
records for one person all point to the same `person_key`.

**Program rename (SCD Type 2).** "Software Engineering" was renamed "Full-Stack Software
Engineering" on 2026-03-01 and its fee rose from 200,000 to 210,000 KES. `dim_program` keeps
one row per name version with `valid_from` / `valid_to` (exclusive), and both rows share
`program_lineage = 'software-engineering'`. Facts point to the version in effect on the event
date, so historical reports show the name that was in use. Funnel reports group by
`program_lineage` so the two names count as one program. A partial unique index allows only
one current version per lineage.

Type 2 was chosen over overwriting the name (Type 1) because fees are tied to the name version:
revenue for a January 2026 intake must use the 200,000 fee, not the current one.

**Intake attribution.** A lead belongs to the first intake whose `start_date` is at least 14 days
after the lead's `created_date`. Leads created too late for the last known intake have no intake
(`intake_key` is NULL). Applications and payments carry the intake chosen on the application.

**Money.** All reported money is in KES. Facts keep the original amount and currency next to
`fx_rate` and the KES value, and a check constraint ensures `amount_kes = round(amount_original *
fx_rate, 2)`. Rates come from `ref_fx_rate`, which is effective-dated so a monthly rate table can
replace the static rate without changing the facts.

**Admitted and enrolled.** `fct_application.is_admitted` is true for Admitted, Enrolled and
Withdrawn (everyone offered a place). `is_enrolled` is true for Enrolled. Both are generated
columns, so the definition exists in exactly one place.

## Data dictionary

### dw.dim_person

| Column | Type | Description |
| --- | --- | --- |
| `person_key` | bigint | Surrogate key |
| `identity_key` | text | `email:<email>` or `phone:<phone>`; unique |
| `email` | text | Normalised email; unique when present |
| `phone` | text | E.164 phone, e.g. `+254712345678` |
| `full_name` | text | Name as title case. Personal data |
| `person_token` | text | Keyed pseudonym (HMAC-SHA256) that analysts see instead of contact details; see `docs/governance.md` |

### dw.dim_program

| Column | Type | Description |
| --- | --- | --- |
| `program_key` | bigint | Surrogate key for one name version |
| `program_lineage` | text | Stable id across renames, e.g. `software-engineering` |
| `program_name` | text | Name in use during this version |
| `valid_from` | date | First day this name applies |
| `valid_to` | date | Day the next version starts (exclusive); NULL if current |
| `is_current` | boolean | True for the version in use today |

### dw.dim_intake

| Column | Type | Description |
| --- | --- | --- |
| `intake_key` | bigint | Surrogate key |
| `intake_code` | text | `YYYY-MM`, as in `intakes.csv` |
| `start_date` | date | First day of classes |
| `next_start_date` | date | Start of the following intake; NULL for the last |

### dw.dim_campaign and dw.dim_channel

| Column | Type | Description |
| --- | --- | --- |
| `campaign_key` | bigint | Surrogate key |
| `campaign_name` | text | Canonical name, e.g. `Facebook - Data Science`; includes offline campaigns and `Unattributed` |
| `channel_key` | bigint | Channel the campaign runs on |
| `program_lineage` | text | Program targeted; NULL for brand and offline campaigns |
| `is_paid` | boolean | True when spend is recorded in `campaigns.csv` |
| `channel_name` | text | `dim_channel`: normalised lead source, e.g. Facebook, Google Ads, Referral |

### dw.dim_date

One row per day, 2024-01-01 to 2027-12-31. `date_key` is `YYYYMMDD`; also `year`, `quarter`,
`month`, `month_name`, `month_start`, `iso_week`, `day_of_week` (1 = Monday) and `is_weekend`.

### dw.ref_fx_rate and dw.ref_program_fee

| Column | Type | Description |
| --- | --- | --- |
| `currency` | char(3) | ISO code, e.g. `USD` |
| `valid_from` | date | First day the rate applies |
| `rate_to_kes` | numeric | KES per 1 unit of currency |
| `source` | text | Where the rate came from |
| `program_key` | bigint | `ref_program_fee`: program name version the fee belongs to |
| `effective_from` | date | First day the fee applies |
| `fee_kes` | numeric | Full program fee in KES |

### dw.fct_lead

| Column | Type | Description |
| --- | --- | --- |
| `lead_id` | text | Salesforce lead id |
| `person_key` | bigint | Person the lead belongs to |
| `program_key` | bigint | Program of interest, version in effect on `created_date` |
| `campaign_key` | bigint | Matched campaign, or `Unattributed` |
| `channel_key` | bigint | Normalised lead source |
| `intake_key` | bigint | Attributed intake (14-day rule); NULL if none |
| `created_date_key` | integer | Date the lead was created |
| `updated_at` | timestamptz | Last Salesforce update; picks the latest duplicate |

### dw.fct_application

| Column | Type | Description |
| --- | --- | --- |
| `application_id` | text | Admissions tool id |
| `lead_id` | text | Lead id given on the application; may be blank or unmatched |
| `person_key` | bigint | Applicant |
| `program_key` | bigint | Program version in effect on `applied_date` |
| `intake_key` | bigint | Intake applied for |
| `status` | text | Applied, Admitted, Enrolled, Rejected or Withdrawn |
| `applied_date_key` | integer | Date applied; NULL when the source date was impossible (a future date) |
| `decision_date_key` | integer | Date decided; NULL while awaiting a decision |
| `is_admitted` | boolean | Offered a place: Admitted, Enrolled or Withdrawn |
| `is_enrolled` | boolean | Status is Enrolled |
| `is_lead_matched` | boolean | `lead_id` found in `fct_lead` |

### dw.fct_payment

| Column | Type | Description |
| --- | --- | --- |
| `transaction_id` | text | Finance transaction id, de-duplicated |
| `application_id` | text | Application the payment is for |
| `person_key`, `program_key`, `intake_key` | bigint | Copied from the application for star joins |
| `payment_date_key` | integer | Date paid or refunded |
| `amount_original` | numeric | Amount in original currency; refunds negative |
| `currency` | char(3) | KES or USD |
| `fx_rate` | numeric | KES per unit of currency used for this row |
| `amount_kes` | numeric | `amount_original * fx_rate`, rounded to cents |
| `is_refund` | boolean | True for refunds |

### dw.fct_campaign_spend

| Column | Type | Description |
| --- | --- | --- |
| `campaign_key` | bigint | Campaign |
| `month_date_key` | integer | First day of the spend month |
| `spend_original` | numeric | Spend in original currency |
| `currency` | char(3) | KES or USD (read from the spend text when the column is blank) |
| `fx_rate` | numeric | KES per unit of currency |
| `spend_kes` | numeric | Spend in KES |

### ops tables

| Table | Holds |
| --- | --- |
| `ops.pipeline_run` | One row per run: `run_id`, trigger, `as_of_date`, status (running, success, failed), timings, `step_counts` (rows per step), `error_message` |
| `ops.dq_result` | One row per check per run: name, type, table, severity (critical or warning), passed, observed value |
| `ops.rejects` | One row per rejected source row and reason: source file and row number, `reason_code`, the row as delivered (`raw_record`), first and last run that saw it |
