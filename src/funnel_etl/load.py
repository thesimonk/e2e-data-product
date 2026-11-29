"""Load: merge staging into the star schema (dw).

Every table is upserted on its natural key. Updates only happen when a value actually changed
(IS DISTINCT FROM), so re-running on the same input leaves the warehouse exactly as it was.
Rows are never deleted: an incremental file may contain only new or changed rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
from sqlalchemy import Connection, text

from funnel_etl.config import PipelineConfig
from funnel_etl.log import log_step
from funnel_etl.mapping import NameMapper

# ---------------------------------------------------------------- program versions (SCD2)


@dataclass(frozen=True)
class ProgramVersion:
    lineage: str
    name: str
    valid_from: date
    valid_to: date | None

    @property
    def is_current(self) -> bool:
        return self.valid_to is None


def program_versions(fees: pd.DataFrame) -> list[ProgramVersion]:
    """Turn program_fees rows into name versions. A new version starts when the name changes;
    a fee change under the same name stays in the same version."""
    versions: list[ProgramVersion] = []
    for lineage, rows in fees.sort_values("effective_from").groupby("program_lineage"):
        starts: list[tuple[str, date]] = []
        for name, effective in zip(rows["program_name"], rows["effective_from"], strict=True):
            if not starts or starts[-1][0] != name:
                starts.append((name, effective))
        for i, (name, valid_from) in enumerate(starts):
            valid_to = starts[i + 1][1] if i + 1 < len(starts) else None
            versions.append(ProgramVersion(lineage, name, valid_from, valid_to))
    return versions


def load_programs(conn: Connection, fees: pd.DataFrame) -> int:
    """Type 2 merge into dim_program. Versions that stop being current are closed first so the
    'one current version per lineage' index is never violated mid-merge."""
    versions = program_versions(fees)
    upsert = text(
        """
        INSERT INTO dw.dim_program (program_lineage, program_name, valid_from, valid_to, is_current)
        VALUES (:lineage, :name, :valid_from, :valid_to, :is_current)
        ON CONFLICT (program_lineage, valid_from) DO UPDATE SET
            program_name = EXCLUDED.program_name,
            valid_to = EXCLUDED.valid_to,
            is_current = EXCLUDED.is_current
        WHERE (dim_program.program_name, dim_program.valid_to, dim_program.is_current)
            IS DISTINCT FROM (EXCLUDED.program_name, EXCLUDED.valid_to, EXCLUDED.is_current)
        """
    )
    for current in (False, True):
        params = [
            {
                "lineage": v.lineage,
                "name": v.name,
                "valid_from": v.valid_from,
                "valid_to": v.valid_to,
                "is_current": v.is_current,
            }
            for v in versions
            if v.is_current is current
        ]
        if params:
            conn.execute(upsert, params)
    return len(versions)


# ---------------------------------------------------------------- SQL merges from staging

_MERGES: dict[str, str] = {
    "dim_intake": """
        INSERT INTO dw.dim_intake (intake_code, start_date, next_start_date)
        SELECT intake_code, start_date, next_start_date FROM staging.intakes
        ON CONFLICT (intake_code) DO UPDATE SET
            start_date = EXCLUDED.start_date,
            next_start_date = EXCLUDED.next_start_date
        WHERE (dim_intake.start_date, dim_intake.next_start_date)
            IS DISTINCT FROM (EXCLUDED.start_date, EXCLUDED.next_start_date)
    """,
    "ref_program_fee": """
        INSERT INTO dw.ref_program_fee (program_key, effective_from, fee_kes)
        SELECT p.program_key, f.effective_from, f.fee_kes
        FROM staging.program_fees f
        JOIN dw.dim_program p
          ON p.program_lineage = f.program_lineage
         AND p.program_name = f.program_name
         AND f.effective_from >= p.valid_from
         AND (p.valid_to IS NULL OR f.effective_from < p.valid_to)
        ON CONFLICT (program_key, effective_from) DO UPDATE SET fee_kes = EXCLUDED.fee_kes
        WHERE ref_program_fee.fee_kes IS DISTINCT FROM EXCLUDED.fee_kes
    """,
    "dim_person": """
        INSERT INTO dw.dim_person (identity_key, email, phone, full_name, person_token)
        SELECT identity_key, email, phone, full_name, person_token FROM staging.people
        ON CONFLICT (identity_key) DO UPDATE SET
            email = EXCLUDED.email,
            phone = EXCLUDED.phone,
            full_name = EXCLUDED.full_name,
            person_token = EXCLUDED.person_token,
            updated_at = now()
        WHERE (dim_person.email, dim_person.phone, dim_person.full_name, dim_person.person_token)
            IS DISTINCT FROM
              (EXCLUDED.email, EXCLUDED.phone, EXCLUDED.full_name, EXCLUDED.person_token)
    """,
    "fct_lead": """
        INSERT INTO dw.fct_lead (
            lead_id, person_key, program_key, campaign_key, channel_key, intake_key,
            created_date_key, updated_at
        )
        SELECT s.lead_id, per.person_key, p.program_key, c.campaign_key, ch.channel_key,
               i.intake_key, to_char(s.created_date, 'YYYYMMDD')::integer,
               s.updated_at AT TIME ZONE 'Africa/Nairobi'
        FROM staging.leads s
        JOIN dw.dim_person per ON per.identity_key = s.identity_key
        JOIN dw.dim_program p
          ON p.program_lineage = s.program_lineage
         AND s.created_date >= p.valid_from
         AND (p.valid_to IS NULL OR s.created_date < p.valid_to)
        JOIN dw.dim_campaign c ON c.campaign_name = s.campaign_name
        JOIN dw.dim_channel ch ON ch.channel_name = s.channel_name
        LEFT JOIN dw.dim_intake i ON i.intake_code = s.intake_code
        ON CONFLICT (lead_id) DO UPDATE SET
            person_key = EXCLUDED.person_key,
            program_key = EXCLUDED.program_key,
            campaign_key = EXCLUDED.campaign_key,
            channel_key = EXCLUDED.channel_key,
            intake_key = EXCLUDED.intake_key,
            created_date_key = EXCLUDED.created_date_key,
            updated_at = EXCLUDED.updated_at
        WHERE (fct_lead.person_key, fct_lead.program_key, fct_lead.campaign_key,
               fct_lead.channel_key, fct_lead.intake_key, fct_lead.created_date_key,
               fct_lead.updated_at)
            IS DISTINCT FROM
              (EXCLUDED.person_key, EXCLUDED.program_key, EXCLUDED.campaign_key,
               EXCLUDED.channel_key, EXCLUDED.intake_key, EXCLUDED.created_date_key,
               EXCLUDED.updated_at)
    """,
    # The program version is the one in effect when the person applied. When the applied date
    # was blanked (impossible in the source), the intake start date is used instead.
    "fct_application": """
        INSERT INTO dw.fct_application (
            application_id, lead_id, person_key, program_key, intake_key, status,
            applied_date_key, decision_date_key, is_lead_matched
        )
        SELECT s.application_id, s.lead_id, per.person_key, p.program_key, i.intake_key,
               s.status, to_char(s.applied_date, 'YYYYMMDD')::integer,
               to_char(s.decision_date, 'YYYYMMDD')::integer, s.lead_matched
        FROM staging.applications s
        JOIN dw.dim_person per ON per.identity_key = s.identity_key
        JOIN dw.dim_intake i ON i.intake_code = s.intake_code
        JOIN dw.dim_program p
          ON p.program_lineage = s.program_lineage
         AND coalesce(s.applied_date, i.start_date) >= p.valid_from
         AND (p.valid_to IS NULL OR coalesce(s.applied_date, i.start_date) < p.valid_to)
        ON CONFLICT (application_id) DO UPDATE SET
            lead_id = EXCLUDED.lead_id,
            person_key = EXCLUDED.person_key,
            program_key = EXCLUDED.program_key,
            intake_key = EXCLUDED.intake_key,
            status = EXCLUDED.status,
            applied_date_key = EXCLUDED.applied_date_key,
            decision_date_key = EXCLUDED.decision_date_key,
            is_lead_matched = EXCLUDED.is_lead_matched
        WHERE (fct_application.lead_id, fct_application.person_key, fct_application.program_key,
               fct_application.intake_key, fct_application.status,
               fct_application.applied_date_key, fct_application.decision_date_key,
               fct_application.is_lead_matched)
            IS DISTINCT FROM
              (EXCLUDED.lead_id, EXCLUDED.person_key, EXCLUDED.program_key,
               EXCLUDED.intake_key, EXCLUDED.status, EXCLUDED.applied_date_key,
               EXCLUDED.decision_date_key, EXCLUDED.is_lead_matched)
    """,
    "fct_payment": """
        INSERT INTO dw.fct_payment (
            transaction_id, application_id, person_key, program_key, intake_key,
            payment_date_key, amount_original, currency, fx_rate, amount_kes, is_refund
        )
        SELECT s.transaction_id, s.application_id, a.person_key, a.program_key, a.intake_key,
               to_char(s.payment_date, 'YYYYMMDD')::integer, s.amount_original, s.currency,
               s.fx_rate, s.amount_kes, s.is_refund
        FROM staging.payments s
        JOIN dw.fct_application a ON a.application_id = s.application_id
        ON CONFLICT (transaction_id) DO UPDATE SET
            application_id = EXCLUDED.application_id,
            person_key = EXCLUDED.person_key,
            program_key = EXCLUDED.program_key,
            intake_key = EXCLUDED.intake_key,
            payment_date_key = EXCLUDED.payment_date_key,
            amount_original = EXCLUDED.amount_original,
            currency = EXCLUDED.currency,
            fx_rate = EXCLUDED.fx_rate,
            amount_kes = EXCLUDED.amount_kes,
            is_refund = EXCLUDED.is_refund
        WHERE (fct_payment.application_id, fct_payment.person_key, fct_payment.program_key,
               fct_payment.intake_key, fct_payment.payment_date_key,
               fct_payment.amount_original, fct_payment.currency, fct_payment.fx_rate,
               fct_payment.amount_kes, fct_payment.is_refund)
            IS DISTINCT FROM
              (EXCLUDED.application_id, EXCLUDED.person_key, EXCLUDED.program_key,
               EXCLUDED.intake_key, EXCLUDED.payment_date_key, EXCLUDED.amount_original,
               EXCLUDED.currency, EXCLUDED.fx_rate, EXCLUDED.amount_kes, EXCLUDED.is_refund)
    """,
    "fct_campaign_spend": """
        INSERT INTO dw.fct_campaign_spend (
            campaign_key, month_date_key, spend_original, currency, fx_rate, spend_kes
        )
        SELECT c.campaign_key, to_char(s.month_start, 'YYYYMMDD')::integer, s.spend_original,
               s.currency, s.fx_rate, s.spend_kes
        FROM staging.campaigns s
        JOIN dw.dim_campaign c ON c.campaign_name = s.campaign_name
        ON CONFLICT (campaign_key, month_date_key) DO UPDATE SET
            spend_original = EXCLUDED.spend_original,
            currency = EXCLUDED.currency,
            fx_rate = EXCLUDED.fx_rate,
            spend_kes = EXCLUDED.spend_kes
        WHERE (fct_campaign_spend.spend_original, fct_campaign_spend.currency,
               fct_campaign_spend.fx_rate, fct_campaign_spend.spend_kes)
            IS DISTINCT FROM
              (EXCLUDED.spend_original, EXCLUDED.currency, EXCLUDED.fx_rate, EXCLUDED.spend_kes)
    """,
}


# ---------------------------------------------------------------- config-driven dimensions


def load_fx_rates(conn: Connection, config: PipelineConfig) -> int:
    conn.execute(
        text(
            """
            INSERT INTO dw.ref_fx_rate (currency, valid_from, rate_to_kes, source)
            VALUES (:currency, :valid_from, :rate, :source)
            ON CONFLICT (currency, valid_from) DO UPDATE SET
                rate_to_kes = EXCLUDED.rate_to_kes, source = EXCLUDED.source
            WHERE (ref_fx_rate.rate_to_kes, ref_fx_rate.source)
                IS DISTINCT FROM (EXCLUDED.rate_to_kes, EXCLUDED.source)
            """
        ),
        [
            {
                "currency": r.currency,
                "valid_from": r.valid_from,
                "rate": r.rate_to_kes,
                "source": r.source,
            }
            for r in config.fx_rates
        ],
    )
    return len(config.fx_rates)


def load_channels(conn: Connection, config: PipelineConfig) -> int:
    conn.execute(
        text(
            """
            INSERT INTO dw.dim_channel (channel_name, is_paid) VALUES (:name, :paid)
            ON CONFLICT (channel_name) DO UPDATE SET is_paid = EXCLUDED.is_paid
            WHERE dim_channel.is_paid IS DISTINCT FROM EXCLUDED.is_paid
            """
        ),
        [{"name": name, "paid": c.paid} for name, c in config.channels.items()],
    )
    return len(config.channels)


def load_campaigns(conn: Connection, config: PipelineConfig, mapper: NameMapper) -> int:
    """Every campaign seen in leads or spend, plus the configured offline campaigns."""
    names = set(config.campaigns.offline)
    for table in ("leads", "campaigns"):
        names |= set(
            conn.execute(text(f"SELECT DISTINCT campaign_name FROM staging.{table}")).scalars()
        )
    params = []
    for name in sorted(names):
        info = mapper.campaign_info(name)
        params.append(
            {"name": name, "channel": info.channel, "program": info.program, "paid": info.is_paid}
        )
    conn.execute(
        text(
            """
            INSERT INTO dw.dim_campaign (campaign_name, channel_key, program_lineage, is_paid)
            SELECT :name, (SELECT channel_key FROM dw.dim_channel WHERE channel_name = :channel),
                   :program, :paid
            ON CONFLICT (campaign_name) DO UPDATE SET
                channel_key = EXCLUDED.channel_key,
                program_lineage = EXCLUDED.program_lineage,
                is_paid = EXCLUDED.is_paid
            WHERE (dim_campaign.channel_key, dim_campaign.program_lineage, dim_campaign.is_paid)
                IS DISTINCT FROM (EXCLUDED.channel_key, EXCLUDED.program_lineage, EXCLUDED.is_paid)
            """
        ),
        params,
    )
    return len(params)


# ---------------------------------------------------------------- completeness

# Facts are merged with inner joins to the dimensions, so a staged row with no matching
# dimension row would be silently skipped. These queries count such rows; any count above
# zero fails the run.
_MISSING: dict[str, str] = {
    "fct_lead": "SELECT count(*) FROM staging.leads s "
    "LEFT JOIN dw.fct_lead f USING (lead_id) WHERE f.lead_id IS NULL",
    "fct_application": "SELECT count(*) FROM staging.applications s "
    "LEFT JOIN dw.fct_application f USING (application_id) WHERE f.application_id IS NULL",
    "fct_payment": "SELECT count(*) FROM staging.payments s "
    "LEFT JOIN dw.fct_payment f USING (transaction_id) WHERE f.transaction_id IS NULL",
    "fct_campaign_spend": "SELECT count(*) FROM staging.campaigns s "
    "JOIN dw.dim_campaign c USING (campaign_name) "
    "LEFT JOIN dw.fct_campaign_spend f ON f.campaign_key = c.campaign_key "
    "AND f.month_date_key = to_char(s.month_start, 'YYYYMMDD')::integer "
    "WHERE f.campaign_key IS NULL",
}


class LoadIncompleteError(RuntimeError):
    """Staged rows did not reach the warehouse because a dimension lookup failed."""


def check_complete(conn: Connection) -> None:
    missing = {t: conn.execute(text(sql)).scalar_one() for t, sql in _MISSING.items()}
    missing = {t: n for t, n in missing.items() if n}
    if missing:
        raise LoadIncompleteError(f"staged rows missing from the warehouse: {missing}")


# ---------------------------------------------------------------- marts

MARTS = (  # in dependency order
    "mart.application_outcome",
    "mart.channel_month",
    "mart.lead_funnel_daily",
    "mart.channel_month_program",
    "mart.payment_daily",
)


def refresh_marts(conn: Connection) -> None:
    """Refresh the materialised views inside the run's transaction. CONCURRENTLY lets the
    dashboard keep reading the old contents until the run commits."""
    for view in MARTS:
        conn.execute(text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view}"))
        log_step("refresh", view, rows_in=0, rows_out=0)


# ---------------------------------------------------------------- entry point


def load_warehouse(conn: Connection, config: PipelineConfig, mapper: NameMapper) -> dict:
    """Merge all staging tables into dw, dimensions before facts. Returns rows changed per table."""
    counts: dict[str, int] = {}

    def merge(table: str) -> None:
        changed = conn.execute(text(_MERGES[table])).rowcount
        counts[table] = changed
        log_step("load", table, rows_in=changed, rows_out=changed)

    counts["ref_fx_rate"] = load_fx_rates(conn, config)
    counts["dim_channel"] = load_channels(conn, config)
    merge("dim_intake")
    fees = pd.read_sql(text("SELECT * FROM staging.program_fees"), conn)
    counts["dim_program"] = load_programs(conn, fees)
    merge("ref_program_fee")
    counts["dim_campaign"] = load_campaigns(conn, config, mapper)
    merge("dim_person")
    for fact in ("fct_lead", "fct_application", "fct_payment", "fct_campaign_spend"):
        merge(fact)
    check_complete(conn)
    return counts
