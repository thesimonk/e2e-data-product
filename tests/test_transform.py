from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from funnel_etl.clean import normalise_name, parse_amount
from funnel_etl.config import load_config
from funnel_etl.extract import record_hash
from funnel_etl.mapping import NameMapper
from funnel_etl.pipeline import run_pipeline
from funnel_etl.transform import (
    attribute_intake,
    transform_applications,
    transform_intakes,
    transform_leads,
    transform_program_fees,
)

REPO = Path(__file__).resolve().parents[1]
CONFIG = load_config(REPO / "config" / "pipeline.yaml")
MAPPER = NameMapper(CONFIG)
AS_OF = date(2026, 11, 20)
LEAD_COLS = CONFIG.sources["leads"].columns


def raw_frame(columns: list[str], rows: list[list[str]]) -> pd.DataFrame:
    """Build a raw-layer frame the way extract does: text values plus metadata."""
    df = pd.DataFrame(rows, columns=columns)
    df["source_file"] = "test.csv"
    df["source_row_number"] = range(1, len(df) + 1)
    df["record_hash"] = [record_hash(r) for r in rows]
    return df


def lead(**overrides: str) -> list[str]:
    row = {
        "lead_id": "L-1",
        "email": "Ann.B+fb@Mail.example",
        "phone": "0712 345 678",
        "full_name": "  ANN   BETT ",
        "program_interest": "DS",
        "campaign": "FB_Jan_DS",
        "source": "fb",
        "created_date": "15/01/2026",
        "updated_at": "2026-01-16 09:00:00",
    }
    row.update(overrides)
    return [row[c] for c in LEAD_COLS]


INTAKES = pd.DataFrame(
    {
        "intake_code": ["2026-01", "2026-03", "2026-05"],
        "start_date": [date(2026, 1, 12), date(2026, 3, 9), date(2026, 5, 11)],
    }
)


# ---------------------------------------------------------------- small helpers


def test_normalise_name():
    assert normalise_name("  MARY   WANJIKU ") == "Mary Wanjiku"
    assert normalise_name("") is None


@pytest.mark.parametrize(
    "raw, expected",
    [("200000", Decimal("200000")), ("387.60", Decimal("387.60")), ("-50,000", Decimal("-50000"))],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw, "amount") == expected


@pytest.mark.parametrize(
    "created, expected",
    [
        (date(2025, 12, 1), "2026-01"),  # 42 days before Jan intake
        (date(2025, 12, 29), "2026-01"),  # exactly 14 days before: still in time
        (date(2025, 12, 30), "2026-03"),  # 13 days before: too late, next intake
        (date(2026, 5, 1), None),  # after the last known intake cut-off
    ],
)
def test_attribute_intake_uses_14_day_rule(created, expected):
    intakes = list(zip(INTAKES["intake_code"], INTAKES["start_date"], strict=True))
    assert attribute_intake(created, intakes, 14) == expected


# ---------------------------------------------------------------- leads


def test_transform_leads_cleans_every_field():
    result = transform_leads(raw_frame(LEAD_COLS, [lead()]), LEAD_COLS, MAPPER, INTAKES, AS_OF, 14)

    assert result.rejects.empty
    row = result.clean.iloc[0]
    assert row["email"] == "ann.b@mail.example"
    assert row["phone"] == "+254712345678"
    assert row["full_name"] == "Ann Bett"
    assert row["program_lineage"] == "data-science"
    assert row["campaign_name"] == "Facebook - Data Science"
    assert row["campaign_matched"]
    assert row["channel_name"] == "Facebook"
    assert row["created_date"] == date(2026, 1, 15)
    assert row["updated_at"] == datetime(2026, 1, 16, 9, 0)
    assert row["intake_code"] == "2026-03"  # Jan 15 is too late for the Jan 12 intake
    assert row["source_row_number"] == 1


def test_unmatched_campaign_is_kept_as_unattributed_and_flagged():
    result = transform_leads(
        raw_frame(LEAD_COLS, [lead(campaign="Summer Promo"), lead(lead_id="L-2", campaign="N/A")]),
        LEAD_COLS,
        MAPPER,
        INTAKES,
        AS_OF,
        14,
    )

    assert list(result.clean["campaign_name"]) == ["Unattributed", "Unattributed"]
    assert list(result.clean["campaign_matched"]) == [False, True]


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"program_interest": "Basket Weaving"}, "UNKNOWN_PROGRAM"),
        ({"source": "Carrier pigeon"}, "UNKNOWN_CHANNEL"),
        ({"created_date": "2027-01-01"}, "FUTURE_DATE"),
        ({"created_date": "31/02/2026"}, "BAD_DATE"),
        ({"lead_id": " "}, "MISSING_VALUE"),
        ({"email": "", "phone": "123"}, "NO_CONTACT"),
        ({"email": "not-an-email"}, "INVALID_EMAIL"),
    ],
)
def test_bad_leads_are_rejected_with_reason(overrides, reason):
    result = transform_leads(
        raw_frame(LEAD_COLS, [lead(**overrides)]), LEAD_COLS, MAPPER, INTAKES, AS_OF, 14
    )

    assert result.clean.empty
    reject = result.rejects.iloc[0]
    assert reject["reason_code"] == reason
    assert reject["raw_record"]["lead_id"] == lead(**overrides)[0]  # stored as delivered


def test_repeated_lead_id_keeps_first_and_rejects_the_rest():
    result = transform_leads(
        raw_frame(LEAD_COLS, [lead(), lead(full_name="Someone Else")]),
        LEAD_COLS,
        MAPPER,
        INTAKES,
        AS_OF,
        14,
    )

    assert len(result.clean) == 1
    assert result.clean.iloc[0]["full_name"] == "Ann Bett"
    assert list(result.rejects["reason_code"]) == ["DUPLICATE_KEY"]
    assert result.rejects.iloc[0]["source_row_number"] == 2


# ---------------------------------------------------------------- reference tables


def test_transform_intakes_sets_next_start_date():
    cols = CONFIG.sources["intakes"].columns
    raw = raw_frame(
        cols, [["2026-03", "2026-03-09"], ["2026-01", "2026-01-12"], ["Jan", "2026-01-01"]]
    )

    result = transform_intakes(raw, cols)

    assert list(result.clean["intake_code"]) == ["2026-01", "2026-03"]  # sorted by start
    assert list(result.clean["next_start_date"]) == [date(2026, 3, 9), None]
    assert list(result.rejects["reason_code"]) == ["INVALID_INTAKE"]


def test_transform_program_fees_maps_both_names_to_one_lineage():
    cols = CONFIG.sources["program_fees"].columns
    raw = raw_frame(
        cols,
        [
            ["Software Engineering", "2025-01-01", "200000"],
            ["Full-Stack Software Engineering", "2026-03-01", "210000"],
            ["Data Science", "2025-01-01", "free"],
        ],
    )

    result = transform_program_fees(raw, cols, MAPPER)

    assert set(result.clean["program_lineage"]) == {"software-engineering"}
    assert list(result.clean["fee_kes"]) == [Decimal("200000"), Decimal("210000")]
    assert list(result.rejects["reason_code"]) == ["BAD_AMOUNT"]


# ---------------------------------------------------------------- integration


@pytest.mark.integration
def test_pipeline_stages_real_data_and_rerun_does_not_duplicate_rejects(engine):
    data_dir = REPO / "data" / "raw"

    def counts():
        with engine.connect() as conn:
            return {
                t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
                for t in ["staging.intakes", "staging.program_fees", "staging.leads", "ops.rejects"]
            }

    run_pipeline(engine, CONFIG, data_dir, AS_OF)
    first = counts()
    run_pipeline(engine, CONFIG, data_dir, AS_OF)
    second = counts()

    assert first == second
    assert first["staging.intakes"] == 7
    assert first["staging.program_fees"] == 5
    assert first["staging.leads"] == 20000  # every lead in the delivered file is clean


@pytest.mark.integration
def test_rejects_are_written_once_and_updated_on_rerun(engine, tmp_path):
    for name in CONFIG.sources:
        source_file = CONFIG.sources[name].file
        (tmp_path / source_file).write_bytes((REPO / "data" / "raw" / source_file).read_bytes())
    bad = ",".join(lead(lead_id="L-BAD", program_interest="Basket Weaving"))
    with (tmp_path / "leads.csv").open("a") as f:
        f.write(bad + "\n")

    def bad_rejects():
        with engine.connect() as conn:
            return conn.execute(
                text(
                    "SELECT reason_code, first_run_id, last_run_id FROM ops.rejects "
                    "WHERE raw_record->>'lead_id' = 'L-BAD'"
                )
            ).all()

    first_run = run_pipeline(engine, CONFIG, tmp_path, AS_OF)
    second_run = run_pipeline(engine, CONFIG, tmp_path, AS_OF)

    rows = bad_rejects()
    assert len(rows) == 1
    assert rows[0].reason_code == "UNKNOWN_PROGRAM"
    assert (str(rows[0].first_run_id), str(rows[0].last_run_id)) == (first_run, second_run)


# ---------------------------------------------------------------- applications

APP_COLS = CONFIG.sources["applications"].columns
INTAKE_CODES = {"2026-01", "2026-03", "2026-05"}


def application(**overrides: str) -> list[str]:
    row = {
        "application_id": "APP-1",
        "lead_id": "L-1",
        "email": "Ann.B+ads@Mail.example",
        "program": "Software Eng",
        "intake": "2026-03",
        "status": "ENROLLED ",
        "applied_date": "2026-02-01",
        "decision_date": "10/02/2026",
    }
    row.update(overrides)
    return [row[c] for c in APP_COLS]


def run_apps(*rows, lead_ids=frozenset({"L-1"})):
    raw = raw_frame(APP_COLS, list(rows))
    return transform_applications(raw, APP_COLS, MAPPER, INTAKE_CODES, set(lead_ids), AS_OF)


def test_transform_applications_cleans_every_field():
    result = run_apps(application())

    assert result.rejects.empty
    row = result.clean.iloc[0]
    assert row["email"] == "ann.b@mail.example"
    assert row["lead_matched"]
    assert row["program_lineage"] == "software-engineering"
    assert row["status"] == "Enrolled"
    assert (row["applied_date"], row["decision_date"]) == (date(2026, 2, 1), date(2026, 2, 10))
    assert row["decision_date_issue"] is None
    assert row["applied_date_issue"] is None


@pytest.mark.parametrize(
    "decision, issue",
    [("2026-01-15", "BEFORE_APPLIED"), ("2026-12-01", "FUTURE")],
)
def test_impossible_decision_date_is_blanked_and_flagged_not_rejected(decision, issue):
    result = run_apps(application(decision_date=decision))

    assert result.rejects.empty
    row = result.clean.iloc[0]
    assert row["decision_date"] is None
    assert row["decision_date_issue"] == issue


def test_unknown_lead_id_is_kept_and_flagged():
    result = run_apps(application(lead_id="L-404"), application(application_id="APP-2", lead_id=""))

    assert list(result.clean["lead_matched"]) == [False, False]
    assert result.clean["lead_id"].iloc[0] == "L-404"
    assert pd.isna(result.clean["lead_id"].iloc[1])  # blank lead_id becomes missing


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"intake": "2030-01"}, "INVALID_INTAKE"),
        ({"status": "Deferred"}, "INVALID_STATUS"),
        ({"email": "", "lead_id": "L-404"}, "NO_CONTACT"),
    ],
)
def test_bad_applications_are_rejected_with_reason(overrides, reason):
    result = run_apps(application(**overrides))

    assert result.clean.empty
    assert list(result.rejects["reason_code"]) == [reason]


def test_application_without_email_is_kept_when_lead_matches():
    result = run_apps(application(email=""))

    assert result.rejects.empty
    assert result.clean.iloc[0]["email"] is None


def test_future_applied_date_is_blanked_and_flagged_and_decision_kept():
    # Seen in the data: applied 2027-01-03, decided 2026-01-27 (a year typo)
    result = run_apps(application(applied_date="2027-01-03", decision_date="2026-01-27"))

    assert result.rejects.empty
    row = result.clean.iloc[0]
    assert row["applied_date"] is None
    assert row["applied_date_issue"] == "FUTURE"
    assert row["decision_date"] == date(2026, 1, 27)
    assert row["decision_date_issue"] is None
