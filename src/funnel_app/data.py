"""Data-access layer: every query the dashboard runs lives in this module.

Callbacks call these methods and receive pandas DataFrames; there is no SQL anywhere else in the
app. Results are cached, and the cache key includes the latest successful pipeline run, so a new
load is visible on the next request without waiting for the cache to expire.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
from flask_caching import Cache
from sqlalchemy import Engine, text


@dataclass(frozen=True)
class Filters:
    """Shared dashboard filters. Empty tuples mean 'all'."""

    intakes: tuple[str, ...] = ()
    programs: tuple[str, ...] = ()  # program lineages
    date_from: date | None = None
    date_to: date | None = None

    def params(self) -> dict:
        return {
            "intakes": list(self.intakes),
            "programs": list(self.programs),
            "all_intakes": not self.intakes,
            "all_programs": not self.programs,
            "date_from": self.date_from or date(1900, 1, 1),
            "date_to": self.date_to or date(2999, 12, 31),
            "no_date_filter": self.date_from is None and self.date_to is None,
        }


class DataAccess:
    def __init__(self, engine: Engine, cache: Cache) -> None:
        self.engine = engine
        self.cache = cache

    # ------------------------------------------------------------ plumbing

    def _query(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        with self.engine.connect() as conn:
            return pd.read_sql(text(sql), conn, params=params or {})

    def data_version(self) -> str:
        """Id of the latest successful run; part of every cache key."""
        key = "data_version"
        version = self.cache.get(key)
        if version is None:
            rows = self._query(
                "SELECT run_id::text FROM ops.pipeline_run WHERE status = 'success' "
                "ORDER BY finished_at DESC LIMIT 1"
            )
            version = rows.iloc[0, 0] if len(rows) else "none"
            self.cache.set(key, version, timeout=30)
        return version

    def _cached(self, name: str, sql: str, filters: Filters | None = None) -> pd.DataFrame:
        key = f"{name}:{self.data_version()}:{filters!r}"
        df = self.cache.get(key)
        if df is None:
            df = self._query(sql, filters.params() if filters else None)
            self.cache.set(key, df)
        return df

    # ------------------------------------------------------------ status and filter options

    def run_status(self) -> dict:
        """Latest run (any outcome) and the last successful refresh. Never cached."""
        rows = self._query(
            """
            SELECT
              (SELECT finished_at FROM ops.pipeline_run WHERE status = 'success'
               ORDER BY finished_at DESC LIMIT 1) AS last_refreshed,
              (SELECT row_to_json(r) FROM (
                 SELECT status, started_at, finished_at, error_message
                 FROM ops.pipeline_run ORDER BY started_at DESC LIMIT 1) r) AS latest
            """
        )
        row = rows.iloc[0]
        latest = row["latest"] or {}
        return {
            "last_refreshed": row["last_refreshed"],
            "latest_status": latest.get("status"),
            "latest_started_at": latest.get("started_at"),
            "latest_error": latest.get("error_message"),
        }

    def intakes(self) -> pd.DataFrame:
        return self._cached(
            "intakes", "SELECT intake_code, start_date FROM dw.dim_intake ORDER BY start_date"
        )

    def programs(self) -> pd.DataFrame:
        """One row per program lineage, labelled with its current name."""
        return self._cached(
            "programs",
            "SELECT program_lineage, program_name FROM dw.dim_program WHERE is_current "
            "ORDER BY program_name",
        )

    # ------------------------------------------------------------ admissions funnel

    def funnel(self, filters: Filters) -> pd.DataFrame:
        """Funnel counts by intake and program, by channel, and overall. Definitions match
        sql/queries/q1_funnel_by_intake_program.sql: a lead is a person interested in an
        intake and program, so a person interested in two intakes counts in each and every
        total is the sum of its rows.

        `level` is 'intake_program', 'channel' or 'total'. The date range applies to when each
        step happened: lead created, application submitted.
        """
        return self._cached(
            "funnel",
            """
            WITH leads AS (
                SELECT i.intake_code, f.program_lineage, ch.channel_name,
                       GROUPING(i.intake_code, f.program_lineage, ch.channel_name) AS g,
                       sum(f.leads) AS leads
                FROM mart.lead_funnel_daily f
                JOIN dw.dim_intake i USING (intake_key)
                JOIN dw.dim_channel ch USING (channel_key)
                WHERE (:all_intakes OR i.intake_code = ANY(:intakes))
                  AND (:all_programs OR f.program_lineage = ANY(:programs))
                  AND f.first_lead_date BETWEEN :date_from AND :date_to
                GROUP BY GROUPING SETS ((i.intake_code, f.program_lineage), (ch.channel_name), ())
            ),
            applications AS (
                SELECT i.intake_code, a.program_lineage, ch.channel_name,
                       GROUPING(i.intake_code, a.program_lineage, ch.channel_name) AS g,
                       count(*) AS applications,
                       count(*) FILTER (WHERE a.is_admitted) AS admitted,
                       count(*) FILTER (WHERE a.is_paid) AS paid
                FROM mart.application_outcome a
                JOIN dw.dim_intake i USING (intake_key)
                LEFT JOIN dw.dim_channel ch USING (channel_key)
                WHERE (:all_intakes OR i.intake_code = ANY(:intakes))
                  AND (:all_programs OR a.program_lineage = ANY(:programs))
                  -- with no date range, keep applications whose applied date was blanked
                  AND (:no_date_filter OR a.applied_date BETWEEN :date_from AND :date_to)
                GROUP BY GROUPING SETS ((i.intake_code, a.program_lineage), (ch.channel_name), ())
            )
            SELECT CASE coalesce(l.g, a.g) WHEN 1 THEN 'intake_program'
                                           WHEN 6 THEN 'channel' ELSE 'total' END AS level,
                   coalesce(l.intake_code, a.intake_code) AS intake_code,
                   coalesce(l.program_lineage, a.program_lineage) AS program_lineage,
                   CASE WHEN coalesce(l.g, a.g) = 6
                        THEN coalesce(l.channel_name, a.channel_name, 'No lead record')
                   END AS channel_name,
                   coalesce(l.leads, 0) AS leads,
                   coalesce(a.applications, 0) AS applications,
                   coalesce(a.admitted, 0) AS admitted,
                   coalesce(a.paid, 0) AS paid
            FROM leads l
            FULL JOIN applications a
              ON a.g = l.g
             AND a.intake_code IS NOT DISTINCT FROM l.intake_code
             AND a.program_lineage IS NOT DISTINCT FROM l.program_lineage
             AND a.channel_name IS NOT DISTINCT FROM l.channel_name
            """,
            filters,
        )

    # ------------------------------------------------------------ marketing efficiency

    def marketing(self, filters: Filters) -> pd.DataFrame:
        """Spend, leads and enrolled students per paid channel and month, with 3-month rolling
        cost per lead and per enrolled student. Definitions match
        sql/queries/q2_cost_per_lead_and_enrolled.sql.

        Without a program filter this reads mart.channel_month (exact distinct people per
        channel and month). With one, it reads mart.channel_month_program for those programs;
        brand-awareness spend has no program and is left out. The rolling figures are worked out
        over all months first, then the date range is applied, so the first month shown still
        includes the two before it. The intake filter does not apply: spend is by month.
        """
        return self._cached(
            "marketing",
            """
            WITH monthly AS (
                SELECT channel_name, month_start, spend_kes, leads, enrolled
                FROM mart.channel_month
                WHERE :all_programs
                UNION ALL
                SELECT channel_name, month_start, sum(spend_kes), sum(leads), sum(enrolled)
                FROM mart.channel_month_program
                WHERE NOT :all_programs AND program_lineage = ANY(:programs)
                GROUP BY 1, 2
            ),
            rolling AS (
                SELECT *,
                       sum(spend_kes) OVER w AS spend_3m,
                       sum(leads) OVER w AS leads_3m,
                       sum(enrolled) OVER w AS enrolled_3m
                FROM monthly
                WINDOW w AS (PARTITION BY channel_name ORDER BY month_start
                             ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
            )
            SELECT channel_name, month_start, spend_kes, leads, enrolled,
                   spend_kes / nullif(leads, 0) AS cost_per_lead_kes,
                   spend_kes / nullif(enrolled, 0) AS cost_per_enrolled_kes,
                   spend_3m / nullif(leads_3m, 0) AS rolling_3m_cost_per_lead_kes,
                   spend_3m / nullif(enrolled_3m, 0) AS rolling_3m_cost_per_enrolled_kes
            FROM rolling
            WHERE month_start BETWEEN date_trunc('month', CAST(:date_from AS date))
                                  AND :date_to
            ORDER BY channel_name, month_start
            """,
            filters,
        )

    # ------------------------------------------------------------ revenue (finance only)

    def revenue_by_intake(self, filters: Filters) -> pd.DataFrame:
        """Expected, collected and outstanding fees per intake in KES. Definitions match
        sql/queries/q3_revenue_vs_expected_by_intake.sql. Not affected by the date range:
        these are totals to date for each intake."""
        return self._cached(
            "revenue_by_intake",
            """
            SELECT i.intake_code,
                   count(*) FILTER (WHERE a.is_enrolled) AS enrolled,
                   coalesce(sum(a.fee_kes) FILTER (WHERE a.is_enrolled), 0) AS expected_kes,
                   coalesce(sum(a.net_kes), 0) AS collected_kes,
                   coalesce(sum(a.net_kes) FILTER (WHERE a.is_enrolled), 0)
                       AS collected_from_enrolled_kes,
                   coalesce(sum(a.net_kes) FILTER (WHERE NOT a.is_enrolled), 0)
                       AS kept_from_withdrawals_kes,
                   coalesce(sum(CASE WHEN a.fee_kes - a.net_kes < 5 THEN 0
                                     ELSE a.fee_kes - a.net_kes END)
                            FILTER (WHERE a.is_enrolled), 0) AS outstanding_kes
            FROM mart.application_outcome a
            JOIN dw.dim_intake i USING (intake_key)
            WHERE (:all_intakes OR i.intake_code = ANY(:intakes))
              AND (:all_programs OR a.program_lineage = ANY(:programs))
            GROUP BY i.intake_code, i.start_date
            ORDER BY i.start_date
            """,
            filters,
        )

    def cash_by_month(self, filters: Filters) -> pd.DataFrame:
        """Payments and refunds per month in KES, for the date range and filters."""
        return self._cached(
            "cash_by_month",
            """
            SELECT date_trunc('month', p.payment_date)::date AS month_start,
                   sum(p.paid_kes) AS paid_kes,
                   sum(p.refunded_kes) AS refunded_kes,
                   sum(p.paid_kes) + sum(p.refunded_kes) AS net_kes
            FROM mart.payment_daily p
            JOIN dw.dim_intake i USING (intake_key)
            WHERE (:all_intakes OR i.intake_code = ANY(:intakes))
              AND (:all_programs OR p.program_lineage = ANY(:programs))
              AND p.payment_date BETWEEN :date_from AND :date_to
            GROUP BY 1
            ORDER BY 1
            """,
            filters,
        )

    # ------------------------------------------------------------ time to convert

    def timing(self, filters: Filters) -> pd.DataFrame:
        """Median and 90th percentile days per step, by program. Definitions match
        sql/queries/q4_time_to_convert_by_program.sql. The date range filters the applied date;
        applications whose applied date was blanked are left out."""
        return self._cached(
            "timing",
            """
            WITH d AS (
                SELECT a.program_lineage,
                       a.applied_date - a.first_lead_date AS lead_to_application,
                       a.first_payment_date - a.applied_date AS application_to_payment,
                       a.first_payment_date - a.first_lead_date AS lead_to_payment
                FROM mart.application_outcome a
                JOIN dw.dim_intake i USING (intake_key)
                WHERE a.applied_date IS NOT NULL
                  AND (:all_intakes OR i.intake_code = ANY(:intakes))
                  AND (:all_programs OR a.program_lineage = ANY(:programs))
                  AND a.applied_date BETWEEN :date_from AND :date_to
            )
            SELECT p.program_name, s.step, s.people, s.median_days, s.p90_days
            FROM (
                SELECT program_lineage, 'Lead to application' AS step, 1 AS step_order,
                       count(lead_to_application) AS people,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY lead_to_application)
                           AS median_days,
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY lead_to_application)
                           AS p90_days
                FROM d GROUP BY 1
                UNION ALL
                SELECT program_lineage, 'Application to first payment', 2,
                       count(application_to_payment),
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY application_to_payment),
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY application_to_payment)
                FROM d GROUP BY 1
                UNION ALL
                SELECT program_lineage, 'Lead to first payment', 3,
                       count(lead_to_payment),
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY lead_to_payment),
                       percentile_cont(0.9) WITHIN GROUP (ORDER BY lead_to_payment)
                FROM d GROUP BY 1
            ) s
            JOIN dw.dim_program p ON p.program_lineage = s.program_lineage AND p.is_current
            ORDER BY p.program_name, s.step_order
            """,
            filters,
        )

    # ------------------------------------------------------------ data quality

    def quality_checks(self) -> pd.DataFrame:
        """Check results from the latest run, failures and warnings first. Never cached."""
        return self._query(
            """
            SELECT q.check_name, q.check_type, q.severity, q.passed, q.observed,
                   q.details::json->>'description' AS description
            FROM ops.dq_result q
            WHERE q.run_id = (SELECT run_id FROM ops.pipeline_run
                              ORDER BY started_at DESC LIMIT 1)
            ORDER BY q.passed, q.severity, q.check_name
            """
        )

    def rejects_summary(self) -> pd.DataFrame:
        """Rows rejected by the latest successful run, counted by source and reason. Counts only:
        the rejected rows contain personal data and stay in ops.rejects."""
        return self._cached(
            "rejects_summary",
            """
            SELECT source_name, reason_code, count(*) AS rows_rejected
            FROM ops.rejects
            WHERE last_run_id = (SELECT run_id FROM ops.pipeline_run WHERE status = 'success'
                                 ORDER BY finished_at DESC LIMIT 1)
            GROUP BY 1, 2
            ORDER BY 3 DESC
            """,
        )
