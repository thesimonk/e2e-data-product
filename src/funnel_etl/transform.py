"""Transform: raw text rows -> typed, cleaned staging rows plus rejects.

Each source has a row rule built from the functions in clean.py and mapping.py. A rule
returns the cleaned row or raises RejectRow; the row then goes to ops.rejects with the reason.
Rules run in order and the first failure is the recorded reason.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd
from sqlalchemy import Connection, text

from funnel_etl.clean import (
    Reason,
    RejectRow,
    check_not_future,
    normalise_email,
    normalise_name,
    normalise_phone,
    parse_amount,
    parse_date,
    parse_spend,
    parse_timestamp,
    required,
)
from funnel_etl.config import PipelineConfig
from funnel_etl.mapping import UNATTRIBUTED, NameMapper

META = ["source_file", "source_row_number", "record_hash"]
REJECT_COLUMNS = [*META, "reason_code", "reason_detail", "raw_record"]

Row = dict[str, str]


@dataclass
class TransformResult:
    clean: pd.DataFrame
    rejects: pd.DataFrame


def apply_rules(
    raw: pd.DataFrame,
    columns: list[str],
    rule: Callable[[Row], dict],
    key: tuple[str, ...],
) -> TransformResult:
    """Run `rule` on every raw row; the first row for a key wins.

    A later row with the same key is DUPLICATE_ROW when it is identical to the first after
    cleaning (safe to drop), and DUPLICATE_KEY when its content differs (needs a look).
    """
    clean, rejects = [], []
    seen: dict[tuple, dict] = {}
    for row in raw.to_dict("records"):
        try:
            out = rule(row)
            row_key = tuple(out[k] for k in key)
            if row_key in seen:
                if seen[row_key] == out:
                    raise RejectRow(Reason.DUPLICATE_ROW, f"{row_key} repeats an earlier row")
                raise RejectRow(Reason.DUPLICATE_KEY, f"{row_key} seen earlier with other values")
            seen[row_key] = out
        except RejectRow as err:
            rejects.append(
                {
                    **{k: row[k] for k in META},
                    "reason_code": str(err.reason),
                    "reason_detail": err.detail,
                    "raw_record": {c: row[c] for c in columns},
                }
            )
            continue
        clean.append({**out, **{k: row[k] for k in META}})
    return TransformResult(pd.DataFrame(clean), pd.DataFrame(rejects, columns=REJECT_COLUMNS))


# ---------------------------------------------------------------- reference tables

_INTAKE_RE = re.compile(r"^\d{4}-\d{2}$")


def transform_intakes(raw: pd.DataFrame, columns: list[str]) -> TransformResult:
    def rule(row: Row) -> dict:
        code = required(row["intake"], "intake")
        if not _INTAKE_RE.match(code):
            raise RejectRow(Reason.INVALID_INTAKE, f"intake code is not YYYY-MM: {code!r}")
        return {
            "intake_code": code,
            "start_date": parse_date(required(row["start_date"], "start_date")),
        }

    result = apply_rules(raw, columns, rule, key=("intake_code",))
    if not result.clean.empty:
        result.clean = result.clean.sort_values("start_date").reset_index(drop=True)
        starts = list(result.clean["start_date"])
        result.clean["next_start_date"] = [*starts[1:], None]
    return result


def transform_program_fees(
    raw: pd.DataFrame, columns: list[str], mapper: NameMapper
) -> TransformResult:
    def rule(row: Row) -> dict:
        name = " ".join(required(row["program"], "program").split())
        fee = parse_amount(row["fee_kes"], "fee_kes")
        if fee <= 0:
            raise RejectRow(Reason.BAD_AMOUNT, f"fee_kes must be positive: {fee}")
        return {
            "program_lineage": mapper.program_lineage(name),
            "program_name": name,
            "effective_from": parse_date(required(row["effective_from"], "effective_from")),
            "fee_kes": fee,
        }

    return apply_rules(raw, columns, rule, key=("program_name", "effective_from"))


# ---------------------------------------------------------------- leads


def attribute_intake(created: date, intakes: list[tuple[str, date]], lead_days: int) -> str | None:
    """First intake starting at least `lead_days` after the lead was created (intakes sorted)."""
    earliest = created + timedelta(days=lead_days)
    return next((code for code, start in intakes if start >= earliest), None)


def transform_leads(
    raw: pd.DataFrame,
    columns: list[str],
    mapper: NameMapper,
    intakes: pd.DataFrame,
    as_of: date,
    lead_days: int,
) -> TransformResult:
    intake_starts = sorted(
        zip(intakes["intake_code"], intakes["start_date"], strict=True), key=lambda x: x[1]
    )

    def rule(row: Row) -> dict:
        lead_id = required(row["lead_id"], "lead_id")
        email = normalise_email(row["email"])
        phone = normalise_phone(row["phone"])
        if email is None and phone is None:
            raise RejectRow(Reason.NO_CONTACT, "no usable email or phone")
        created = check_not_future(
            parse_date(required(row["created_date"], "created_date")), as_of, "created_date"
        )
        updated_at = parse_timestamp(required(row["updated_at"], "updated_at"))
        campaign = mapper.campaign(row["campaign"])
        return {
            "lead_id": lead_id,
            "email": email,
            "phone": phone,
            "full_name": normalise_name(row["full_name"]),
            "program_lineage": mapper.program_lineage(row["program_interest"]),
            "campaign_name": campaign or UNATTRIBUTED,
            "campaign_matched": campaign is not None,
            "channel_name": mapper.channel(row["source"]),
            "created_date": created,
            "updated_at": updated_at,
            "intake_code": attribute_intake(created, intake_starts, lead_days),
        }

    return apply_rules(raw, columns, rule, key=("lead_id",))


# ---------------------------------------------------------------- database helpers


def read_current(
    conn: Connection, source: str, columns: list[str], key_columns: list[str]
) -> pd.DataFrame:
    """The current picture of a source across every file delivered so far.

    For each key, all rows come from the newest file that contains that key, so an incremental
    file with only new or changed rows is merged with what earlier files delivered. Rows inside
    that file are all kept (rank, not row_number), so in-file duplicates still reach the
    duplicate rules. Rows with a blank key are taken from the newest file only.
    """
    key = ", ".join(f"btrim(r.{c})" for c in key_columns)
    blank_key = " OR ".join(f"btrim(r.{c}) = ''" for c in key_columns)
    cols = ", ".join([*columns, *META])
    sql = text(
        f"""
        WITH files AS (
            SELECT file_sha256, loaded_at,
                   loaded_at = max(loaded_at) OVER () AS is_newest
            FROM ops.source_file WHERE source_name = :source
        ),
        ranked AS (
            SELECT r.*, f.loaded_at AS file_loaded_at, f.is_newest,
                   ({blank_key}) AS key_is_blank,
                   rank() OVER (
                       PARTITION BY {key} ORDER BY f.loaded_at DESC, f.file_sha256 DESC
                   ) AS file_rank
            FROM raw.{source} r JOIN files f USING (file_sha256)
        )
        SELECT {cols} FROM ranked
        WHERE (NOT key_is_blank AND file_rank = 1) OR (key_is_blank AND is_newest)
        ORDER BY file_loaded_at, source_row_number
        """
    )
    return pd.read_sql(sql, conn, params={"source": source})


def write_staging(conn: Connection, table: str, df: pd.DataFrame) -> int:
    """Replace the contents of staging.<table> with `df`."""
    conn.execute(text(f"TRUNCATE staging.{table}"))
    if df.empty:
        return 0
    cols = list(df.columns)
    sql = text(
        f"INSERT INTO staging.{table} ({', '.join(cols)}) "
        f"VALUES ({', '.join(':' + c for c in cols)})"
    )
    conn.execute(sql, df.astype(object).where(df.notna(), None).to_dict("records"))
    return len(df)


# ---------------------------------------------------------------- applications


def transform_applications(
    raw: pd.DataFrame,
    columns: list[str],
    mapper: NameMapper,
    intake_codes: set[str],
    lead_ids: set[str],
    as_of: date,
) -> TransformResult:
    """Clean applications. An applied or decision date that cannot be right is blanked and
    flagged, not rejected: the status and its payments are still trusted for the funnel and
    revenue, only the timing is doubtful."""

    def rule(row: Row) -> dict:
        application_id = required(row["application_id"], "application_id")
        lead_id = row["lead_id"].strip() or None
        lead_matched = lead_id in lead_ids
        email = normalise_email(row["email"])
        if email is None and not lead_matched:
            raise RejectRow(Reason.NO_CONTACT, "no email and no matching lead_id")
        intake = required(row["intake"], "intake")
        if intake not in intake_codes:
            raise RejectRow(Reason.INVALID_INTAKE, f"intake not in intakes.csv: {intake!r}")
        applied = parse_date(required(row["applied_date"], "applied_date"))
        applied_issue = None
        if applied > as_of:  # a year typo in the source (e.g. 2027 for 2026)
            applied, applied_issue = None, "FUTURE"
        decided = parse_date(row["decision_date"])
        decided_issue = None
        if decided is not None and decided > as_of:
            decided, decided_issue = None, "FUTURE"
        elif decided is not None and applied is not None and decided < applied:
            decided, decided_issue = None, "BEFORE_APPLIED"
        return {
            "application_id": application_id,
            "lead_id": lead_id,
            "lead_matched": lead_matched,
            "email": email,
            "program_lineage": mapper.program_lineage(row["program"]),
            "intake_code": intake,
            "status": mapper.status(row["status"]),
            "applied_date": applied,
            "applied_date_issue": applied_issue,
            "decision_date": decided,
            "decision_date_issue": decided_issue,
        }

    return apply_rules(raw, columns, rule, key=("application_id",))


# ---------------------------------------------------------------- money helpers

CENT = Decimal("0.01")


def to_kes(
    amount: Decimal, currency: str, on: date, config: PipelineConfig
) -> tuple[Decimal, Decimal]:
    """(rate, amount in KES rounded to cents). Unknown currency rejects the row."""
    try:
        rate = config.fx_rate(currency, on)
    except KeyError:
        raise RejectRow(Reason.UNKNOWN_CURRENCY, f"no KES rate for {currency!r} on {on}") from None
    return rate, (amount * rate).quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- payments (4.12, 4.13, 4.15, 4.16)


def transform_payments(
    raw: pd.DataFrame,
    columns: list[str],
    config: PipelineConfig,
    applications: pd.DataFrame,
    as_of: date,
) -> TransformResult:
    """Clean payments and link each one to an application.

    Refunds keep their negative amount so they reduce collected revenue; they are flagged
    is_refund and never counted as a new payment.
    """
    identity_by_app = dict(
        zip(applications["application_id"], applications["identity_key"], strict=True)
    )
    apps_per_email = (
        applications.dropna(subset=["email"]).groupby("email")["application_id"].agg(list)
    )
    sole_app_by_email = {e: ids[0] for e, ids in apps_per_email.items() if len(ids) == 1}

    def rule(row: Row) -> dict:
        transaction_id = required(row["transaction_id"], "transaction_id")
        kind = required(row["type"], "type").lower()
        if kind not in ("payment", "refund"):
            raise RejectRow(Reason.INVALID_TYPE, f"type must be payment or refund: {row['type']!r}")
        amount = parse_amount(row["amount"], "amount")
        if kind == "payment" and amount <= 0:
            raise RejectRow(Reason.BAD_AMOUNT, f"payment amount must be positive: {amount}")
        if kind == "refund" and amount >= 0:
            raise RejectRow(Reason.BAD_AMOUNT, f"refund amount must be negative: {amount}")
        currency = required(row["currency"], "currency").upper()
        paid_on = check_not_future(
            parse_date(required(row["payment_date"], "payment_date")), as_of, "payment_date"
        )
        email = normalise_email(row["student_email"])

        application_id = row["application_id"].strip()
        if application_id not in identity_by_app:
            application_id = sole_app_by_email.get(email)
        if application_id is None:
            raise RejectRow(
                Reason.UNKNOWN_STUDENT,
                f"application_id {row['application_id']!r} not found; "
                "email matches no single application",
            )
        rate, amount_kes = to_kes(amount, currency, paid_on, config)
        return {
            "transaction_id": transaction_id,
            "application_id": application_id,
            "student_email": email,
            "amount_original": amount,
            "currency": currency,
            "fx_rate": rate,
            "amount_kes": amount_kes,
            "payment_date": paid_on,
            "is_refund": kind == "refund",
            "identity_key": identity_by_app[application_id],
        }

    return apply_rules(raw, columns, rule, key=("transaction_id",))


# ---------------------------------------------------------------- campaign spend (4.14)

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def transform_campaigns(
    raw: pd.DataFrame,
    columns: list[str],
    config: PipelineConfig,
    mapper: NameMapper,
    as_of: date,
) -> TransformResult:
    """Clean monthly campaign spend. Missing months stay missing; they are not filled with 0."""

    def rule(row: Row) -> dict:
        name = mapper.campaign(row["campaign"])
        if name is None or not mapper.campaign_info(name).is_paid:
            raise RejectRow(
                Reason.UNKNOWN_CAMPAIGN, f"not a known paid campaign: {row['campaign']!r}"
            )
        channel = mapper.channel(row["channel"])
        if channel != mapper.campaign_info(name).channel:
            raise RejectRow(
                Reason.CHANNEL_MISMATCH, f"channel {channel!r} does not match campaign {name!r}"
            )
        month = _MONTH_RE.match(required(row["month"], "month"))
        if not month or not 1 <= int(month[2]) <= 12:
            raise RejectRow(Reason.BAD_DATE, f"month is not YYYY-MM: {row['month']!r}")
        month_start = check_not_future(date(int(month[1]), int(month[2]), 1), as_of, "month")

        amount, marker = parse_spend(row["spend"])
        column = row["currency"].strip().upper() or None
        if column and marker and column != marker:
            raise RejectRow(
                Reason.CURRENCY_CONFLICT, f"currency column {column} but spend says {marker}"
            )
        currency = column or marker
        if currency is None:
            raise RejectRow(Reason.MISSING_VALUE, "no currency in column or spend text")
        rate, spend_kes = to_kes(amount, currency, month_start, config)
        return {
            "campaign_name": name,
            "channel_name": channel,
            "month_start": month_start,
            "spend_original": amount,
            "currency": currency,
            "fx_rate": rate,
            "spend_kes": spend_kes,
        }

    return apply_rules(raw, columns, rule, key=("campaign_name", "month_start"))
