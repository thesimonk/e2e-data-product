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
    parse_timestamp,
    required,
)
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
    """Run `rule` on every raw row. Later rows repeating a cleaned key are DUPLICATE_KEY."""
    clean, rejects, seen = [], [], set()
    for row in raw.to_dict("records"):
        try:
            out = rule(row)
            row_key = tuple(out[k] for k in key)
            if row_key in seen:
                raise RejectRow(Reason.DUPLICATE_KEY, f"{key} {row_key} already seen in this file")
            seen.add(row_key)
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


def read_raw(conn: Connection, source: str, file_sha256: str, columns: list[str]) -> pd.DataFrame:
    """Raw rows of one delivered file, in file order."""
    cols = ", ".join([*columns, *META])
    sql = text(
        f"SELECT {cols} FROM raw.{source} WHERE file_sha256 = :sha ORDER BY source_row_number"
    )
    return pd.read_sql(sql, conn, params={"sha": file_sha256})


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
