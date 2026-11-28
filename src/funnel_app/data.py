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
        """Funnel counts by intake and program, by channel, and overall (GROUPING SETS, so
        distinct people are counted correctly at every level). Definitions match
        sql/queries/q1_funnel_by_intake_program.sql.

        `level` is 'intake_program', 'channel' or 'total'. The date range applies to when each
        step happened: lead created, application submitted.
        """
        return self._cached(
            "funnel",
            """
            WITH leads AS (
                SELECT i.intake_code, lp.program_lineage, ch.channel_name,
                       GROUPING(i.intake_code, lp.program_lineage, ch.channel_name) AS g,
                       count(DISTINCT lp.person_key) AS leads
                FROM mart.lead_person lp
                JOIN dw.dim_intake i USING (intake_key)
                JOIN dw.dim_channel ch USING (channel_key)
                WHERE (:all_intakes OR i.intake_code = ANY(:intakes))
                  AND (:all_programs OR lp.program_lineage = ANY(:programs))
                  AND lp.first_lead_date BETWEEN :date_from AND :date_to
                GROUP BY GROUPING SETS ((i.intake_code, lp.program_lineage), (ch.channel_name), ())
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
