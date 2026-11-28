"""End-to-end runs on the small fixture (tests/fixtures/small, see its README)."""

import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

from funnel_etl.config import load_config
from funnel_etl.pipeline import run_pipeline

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "small"
CONFIG = load_config(REPO / "config" / "pipeline.yaml")
AS_OF = date(2026, 11, 20)

pytestmark = pytest.mark.integration


@pytest.fixture
def data_dir(tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    return tmp_path


def scalar(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql), params)]


def deliver(data_dir: Path, name: str, lines: list[str]) -> None:
    """Replace a source file, keeping the configured header."""
    header = ",".join(CONFIG.sources[name].columns)
    (data_dir / CONFIG.sources[name].file).write_text("\r\n".join([header, *lines]) + "\r\n")


def test_fixture_loads_with_expected_results(clean_engine, data_dir):
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)

    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_lead") == 7
    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_application") == 6
    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_payment") == 5
    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_campaign_spend") == 4
    assert scalar(clean_engine, "SELECT count(*) FROM dw.dim_person") == 7
    assert rows(clean_engine, "SELECT source_name, reason_code FROM ops.rejects ORDER BY 1, 2") == [
        ("leads", "UNKNOWN_PROGRAM"),
        ("payments", "DUPLICATE_ROW"),
        ("payments", "UNKNOWN_STUDENT"),
    ]
    # Ann's two lead records are one person
    assert (
        scalar(
            clean_engine,
            "SELECT count(DISTINCT person_key) FROM dw.fct_lead "
            "WHERE lead_id IN ('L-001', 'L-002')",
        )
        == 1
    )
    # Brian had no email on his lead; he is identified by his application's email
    assert (
        scalar(
            clean_engine,
            "SELECT p.identity_key FROM dw.fct_lead l JOIN dw.dim_person p USING (person_key) "
            "WHERE l.lead_id = 'L-003'",
        )
        == "email:brian.kip@mail.example"
    )
    # Program name in effect at application time
    assert rows(
        clean_engine,
        "SELECT a.application_id, p.program_name FROM dw.fct_application a "
        "JOIN dw.dim_program p USING (program_key) WHERE a.application_id IN ('APP-2', 'APP-3') "
        "ORDER BY 1",
    ) == [("APP-2", "Software Engineering"), ("APP-3", "Full-Stack Software Engineering")]
    # Net revenue: 100,000 + 775.19 x 129 (= 99,999.51) + 210,000 + 50,000 - 50,000
    assert scalar(clean_engine, "SELECT sum(amount_kes) FROM dw.fct_payment") == Decimal(
        "409999.51"
    )


def test_incremental_file_with_only_new_and_changed_rows_is_merged(clean_engine, data_dir):
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)

    # Next delivery: Gary's lead was updated (new name), one new lead, one new payment
    deliver(
        data_dir,
        "leads",
        [
            "L-008,gary.ouma@mail.example,0712000008,Gary Otieno Ouma,Data Science,TT_Jun_DS,"
            "Tik Tok,2026-06-01,2026-07-01 12:00:00",
            "L-009,ivy.chebet@mail.example,0712000009,Ivy Chebet,Cybersecurity,,Organic,"
            "2026-07-02,2026-07-02 12:00:00",
        ],
    )
    deliver(
        data_dir,
        "payments",
        ["T-7,gary.ouma@mail.example,APP-6,40000,KES,2026-07-10,payment"],
    )
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)

    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_lead") == 8  # 7 kept + 1 new
    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_payment") == 6  # 5 kept + 1 new
    assert scalar(clean_engine, "SELECT count(*) FROM dw.fct_application") == 6  # untouched
    assert (
        scalar(
            clean_engine,
            "SELECT full_name FROM dw.dim_person WHERE email = 'gary.ouma@mail.example'",
        )
        == "Gary Otieno Ouma"
    )
    # The new payment links to an application delivered in the earlier file
    assert (
        scalar(
            clean_engine, "SELECT application_id FROM dw.fct_payment WHERE transaction_id = 'T-7'"
        )
        == "APP-6"
    )


def test_rerunning_after_an_incremental_file_changes_nothing(clean_engine, data_dir):
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)
    deliver(
        data_dir,
        "leads",
        [
            "L-009,ivy.chebet@mail.example,0712000009,Ivy Chebet,Cybersecurity,,Organic,"
            "2026-07-02,2026-07-02 12:00:00"
        ],
    )
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)

    changed = scalar(
        clean_engine,
        "SELECT step_counts->'load' FROM ops.pipeline_run ORDER BY started_at DESC LIMIT 1",
    )
    assert all(changed[t] == 0 for t in ("fct_lead", "fct_payment", "dim_person"))
