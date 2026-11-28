"""Data-quality checks on the warehouse, run after every load.

Each check is a SQL query returning one number, the observed value (usually a count of bad
rows). A check passes when the value is at most `max_allowed`.

Severity decides what happens on failure:
- critical: the run fails and its transaction is rolled back, so the dashboard keeps showing
  the last good load. An alert is sent.
- warning: the data is loaded and the result is recorded for the dashboard. No alert: known,
  accepted issues (such as missing campaign months) would otherwise alert on every run.

Results are written to ops.dq_result for every run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, Engine, text

from funnel_etl.config import PipelineConfig

CRITICAL, WARNING = "critical", "warning"


@dataclass(frozen=True)
class Check:
    name: str
    check_type: str
    table: str
    severity: str
    sql: str
    max_allowed: float = 0
    description: str = ""


@dataclass(frozen=True)
class CheckResult:
    check: Check
    observed: float

    @property
    def passed(self) -> bool:
        return self.observed <= self.check.max_allowed


class DataQualityError(RuntimeError):
    """One or more critical checks failed."""

    def __init__(self, results: list[CheckResult]) -> None:
        failed = [r for r in results if r.check.severity == CRITICAL and not r.passed]
        names = ", ".join(f"{r.check.name}={r.observed:g}" for r in failed)
        super().__init__(f"critical data-quality checks failed: {names}")
        self.results = results


def _not_null(table: str, column: str) -> Check:
    return Check(
        f"not_null.{table}.{column}",
        "not_null",
        f"dw.{table}",
        CRITICAL,
        f"SELECT count(*) FROM dw.{table} WHERE {column} IS NULL",
    )


def _unique(table: str, columns: str, where: str = "true") -> Check:
    return Check(
        f"unique.{table}.{columns.replace(', ', '_')}",
        "unique",
        f"dw.{table}",
        CRITICAL,
        f"SELECT count(*) FROM (SELECT {columns} FROM dw.{table} WHERE {where} "
        f"GROUP BY {columns} HAVING count(*) > 1) d",
    )


def _relationship(table: str, column: str, parent: str, parent_column: str) -> Check:
    return Check(
        f"relationship.{table}.{column}",
        "relationship",
        f"dw.{table}",
        CRITICAL,
        f"SELECT count(*) FROM dw.{table} c LEFT JOIN dw.{parent} p "
        f"ON p.{parent_column} = c.{column} "
        f"WHERE c.{column} IS NOT NULL AND p.{parent_column} IS NULL",
    )


def _accepted(table: str, column: str, values: list[str]) -> Check:
    quoted = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return Check(
        f"accepted_values.{table}.{column}",
        "accepted_values",
        f"dw.{table}",
        CRITICAL,
        f"SELECT count(*) FROM dw.{table} WHERE {column} NOT IN ({quoted})",
    )


def _staged_in_warehouse(source: str, fact: str, key: str) -> Check:
    return Check(
        f"row_count.{source}_staged_vs_{fact}",
        "row_count",
        f"dw.{fact}",
        CRITICAL,
        f"SELECT count(*) FROM staging.{source} s LEFT JOIN dw.{fact} f USING ({key}) "
        f"WHERE f.{key} IS NULL",
        description=f"staged {source} rows missing from dw.{fact}",
    )


def _freshness(table: str, date_key: str, as_of: date, max_days: int) -> Check:
    return Check(
        f"freshness.{table}",
        "freshness",
        f"dw.{table}",
        CRITICAL,
        f"SELECT DATE '{as_of.isoformat()}' - "
        f"coalesce(max(to_date({date_key}::text, 'YYYYMMDD')), DATE '1900-01-01') "
        f"FROM dw.{table}",
        max_allowed=max_days,
        description=f"days since the newest {table} record (as of {as_of})",
    )


def build_checks(config: PipelineConfig, as_of: date) -> list[Check]:
    max_days = config.thresholds.freshness_max_days
    checks: list[Check] = []

    # not-null and uniqueness on keys
    for table, column in [
        ("fct_lead", "lead_id"),
        ("fct_lead", "person_key"),
        ("fct_application", "application_id"),
        ("fct_application", "person_key"),
        ("fct_payment", "transaction_id"),
        ("fct_payment", "application_id"),
        ("fct_payment", "amount_kes"),
        ("fct_campaign_spend", "spend_kes"),
        ("dim_person", "identity_key"),
    ]:
        checks.append(_not_null(table, column))
    checks += [
        _unique("fct_lead", "lead_id"),
        _unique("fct_application", "application_id"),
        _unique("fct_payment", "transaction_id"),
        _unique("fct_campaign_spend", "campaign_key, month_date_key"),
        _unique("dim_person", "email", where="email IS NOT NULL"),
        _unique("dim_program", "program_lineage", where="is_current"),
    ]

    # referential integrity between facts and dimensions
    checks += [
        _relationship("fct_lead", "person_key", "dim_person", "person_key"),
        _relationship("fct_lead", "program_key", "dim_program", "program_key"),
        _relationship("fct_lead", "campaign_key", "dim_campaign", "campaign_key"),
        _relationship("fct_lead", "intake_key", "dim_intake", "intake_key"),
        _relationship("fct_application", "person_key", "dim_person", "person_key"),
        _relationship("fct_application", "intake_key", "dim_intake", "intake_key"),
        _relationship("fct_payment", "application_id", "fct_application", "application_id"),
        _relationship("fct_payment", "person_key", "dim_person", "person_key"),
        _relationship("fct_campaign_spend", "campaign_key", "dim_campaign", "campaign_key"),
    ]

    # accepted values
    checks += [
        _accepted("fct_application", "status", config.statuses),
        _accepted("fct_payment", "currency", sorted({r.currency for r in config.fx_rates})),
        _accepted("fct_campaign_spend", "currency", sorted({r.currency for r in config.fx_rates})),
        _accepted("dim_channel", "channel_name", list(config.channels)),
    ]

    # row-count reconciliation: every staged row reached the warehouse
    checks += [
        _staged_in_warehouse("leads", "fct_lead", "lead_id"),
        _staged_in_warehouse("applications", "fct_application", "application_id"),
        _staged_in_warehouse("payments", "fct_payment", "transaction_id"),
    ]

    # freshness
    checks += [
        _freshness("fct_lead", "created_date_key", as_of, max_days),
        _freshness("fct_application", "applied_date_key", as_of, max_days),
        _freshness("fct_payment", "payment_date_key", as_of, max_days),
    ]

    # warnings worth a look but not worth stopping the load for
    checks += [
        Check(
            "custom.campaign_months_missing",
            "custom",
            "dw.fct_campaign_spend",
            WARNING,
            """
            SELECT count(*) FROM (
                SELECT c.campaign_key, m.month_start
                FROM (SELECT DISTINCT campaign_key FROM dw.fct_campaign_spend) c
                CROSS JOIN (
                    SELECT DISTINCT d.month_start FROM dw.dim_date d
                    WHERE d.date_key BETWEEN (SELECT min(month_date_key) FROM dw.fct_campaign_spend)
                                         AND (SELECT max(month_date_key) FROM dw.fct_campaign_spend)
                ) m
                EXCEPT
                SELECT campaign_key, to_date(month_date_key::text, 'YYYYMMDD')
                FROM dw.fct_campaign_spend
            ) gaps
            """,
            description="campaign-months with no spend row (not filled with zero)",
        ),
        Check(
            "custom.leads_campaign_unrecognised",
            "custom",
            "staging.leads",
            WARNING,
            "SELECT count(*) FROM staging.leads WHERE NOT campaign_matched",
            description="leads whose campaign text matched no known campaign (now Unattributed)",
        ),
        Check(
            "custom.applications_date_blanked",
            "custom",
            "staging.applications",
            WARNING,
            "SELECT count(*) FROM staging.applications "
            "WHERE applied_date_issue IS NOT NULL OR decision_date_issue IS NOT NULL",
            description="applications whose impossible applied or decision date was blanked",
        ),
    ]
    return checks


def reject_share_checks(step_counts: dict, max_share: float) -> list[CheckResult]:
    """Row-count reconciliation per source from the transform counts:
    rows in = rows staged + rows rejected (critical), and the rejected share stays under the
    configured limit (critical: a sudden jump usually means a broken extract)."""
    results = []
    for source, c in step_counts.get("transform", {}).items():
        if "rows_in" not in c:
            continue
        unaccounted = c["rows_in"] - c["rows_out"] - c["rows_rejected"]
        results.append(
            CheckResult(
                Check(
                    f"row_count.{source}_in_equals_out_plus_rejected",
                    "row_count",
                    f"staging.{source}",
                    CRITICAL,
                    "",
                    description="source rows not accounted for as staged or rejected",
                ),
                abs(unaccounted),
            )
        )
        share = c["rows_rejected"] / c["rows_in"] if c["rows_in"] else 0
        results.append(
            CheckResult(
                Check(
                    f"row_count.{source}_reject_share",
                    "row_count",
                    f"staging.{source}",
                    CRITICAL,
                    "",
                    max_allowed=max_share,
                    description="share of source rows rejected",
                ),
                round(share, 4),
            )
        )
    return results


def run_checks(conn: Connection, checks: list[Check]) -> list[CheckResult]:
    return [CheckResult(c, float(conn.execute(text(c.sql)).scalar_one() or 0)) for c in checks]


def record_results(engine: Engine, run_id: str, results: list[CheckResult]) -> None:
    """Write results in their own transaction so they survive a rolled-back run."""
    if not results:
        return
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO ops.dq_result (
                    run_id, check_name, check_type, table_name, severity, passed, observed, details
                )
                VALUES (:run_id, :name, :type, :table, :severity, :passed, :observed, :details)
                ON CONFLICT (run_id, check_name) DO NOTHING
                """
            ),
            [
                {
                    "run_id": run_id,
                    "name": r.check.name,
                    "type": r.check.check_type,
                    "table": r.check.table,
                    "severity": r.check.severity,
                    "passed": r.passed,
                    "observed": r.observed,
                    "details": json.dumps(
                        {"max_allowed": r.check.max_allowed, "description": r.check.description}
                    ),
                }
                for r in results
            ],
        )


def failed(results: list[CheckResult], severity: str) -> list[CheckResult]:
    return [r for r in results if r.check.severity == severity and not r.passed]
