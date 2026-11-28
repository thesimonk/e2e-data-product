# Data model

## Layers

| Schema | Holds | Rules |
| --- | --- | --- |
| `raw` | Source extracts as delivered, every column as text, plus `run_id`, `source_file`, `file_sha256`, `source_row_number`, `loaded_at` | Append-only. Never edited. |
| `staging` | Typed, cleaned rows, one table per source | Rebuilt from `raw` on each run. |
| `dw` | Star schema: `dim_*` and `fct_*` tables | Merged (upsert) from `staging`. Read by queries and the dashboard. |
| `ops` | `pipeline_run`, `dq_result`, `rejects` | Written by the pipeline. `rejects` holds every row that failed a rule, with a reason code. |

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

_To be added with the dimension and fact tables (TODO 2.3 to 2.16)._

## Data dictionary

_To be added with the dimension and fact tables (TODO 2.16)._
