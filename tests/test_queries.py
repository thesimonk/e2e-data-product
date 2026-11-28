"""The five analytical queries in sql/queries, checked against hand-computed answers on the
small fixture (tests/fixtures/small/README.md explains each row)."""

import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

from funnel_etl.pipeline import run_pipeline
from helpers import fixture_config

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "small"
QUERIES = REPO / "sql" / "queries"
AS_OF = date(2026, 11, 20)

pytestmark = pytest.mark.integration


@pytest.fixture
def loaded(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    run_pipeline(clean_engine, fixture_config(), tmp_path, AS_OF)
    return clean_engine


def query(engine, name: str) -> list[dict]:
    sql = (QUERIES / name).read_text()
    with engine.connect() as conn:
        return [dict(r._mapping) for r in conn.execute(text(sql))]


def keyed(rows, *keys):
    return {tuple(r[k] for k in keys): r for r in rows}


def test_q1_funnel(loaded):
    rows = keyed(query(loaded, "q1_funnel_by_intake_program.sql"), "intake_code", "program_name")
    steps = {k: (r["leads"], r["applications"], r["admitted"], r["paid"]) for k, r in rows.items()}

    assert steps == {
        ("2026-01", "Data Science"): (1, 1, 1, 1),  # Ann: L-001, APP-1 enrolled and paid
        ("2026-03", "Data Science"): (1, 0, 0, 0),  # Ann's second lead falls in March
        ("2026-03", "Full-Stack Software Engineering"): (1, 1, 1, 0),  # Brian admitted, unpaid
        ("2026-05", "Full-Stack Software Engineering"): (1, 1, 1, 1),  # Cate paid
        ("2026-05", "Cybersecurity"): (1, 1, 1, 0),  # Dan withdrew and was refunded in full
        ("2026-07", "UI/UX Design"): (1, 1, 0, 0),  # Eve's lead; Hope's rejected application
        ("2026-07", "Data Science"): (1, 1, 0, 0),  # Gary applied, no decision yet
    }
    assert rows[("2026-03", "Full-Stack Software Engineering")]["admitted_to_paid_pct"] == 0
    assert rows[("2026-01", "Data Science")]["lead_to_paid_pct"] == 100


def test_q2_cost_per_lead_and_enrolled(loaded):
    rows = keyed(query(loaded, "q2_cost_per_lead_and_enrolled.sql"), "channel_name", "month_start")

    dec = rows[("Facebook", date(2025, 12, 1))]
    assert (dec["spend_kes"], dec["leads"], dec["enrolled"]) == (Decimal("50500.00"), 1, 1)
    assert dec["cost_per_lead_kes"] == Decimal("50500.00")
    assert dec["cost_per_enrolled_kes"] == Decimal("50500.00")

    jan = rows[("Facebook", date(2026, 1, 1))]
    assert jan["spend_kes"] == Decimal("52245.00")  # $405 x 129
    assert jan["cost_per_enrolled_kes"] is None  # nobody enrolled through Facebook in January
    assert jan["rolling_3m_cost_per_lead_kes"] == Decimal("51372.50")  # (50,500 + 52,245) / 2

    mar = rows[("Google Ads", date(2026, 3, 1))]
    assert (mar["spend_kes"], mar["leads"]) == (Decimal("21000.00"), 0)
    assert mar["cost_per_lead_kes"] is None  # spend with no leads: no cost per lead

    assert {r["channel_name"] for r in rows.values()} == {
        "Facebook",
        "Google Ads",
        "Instagram",
        "LinkedIn",
        "TikTok",
    }  # paid channels only


def test_q3_revenue_vs_expected(loaded):
    rows = keyed(query(loaded, "q3_revenue_vs_expected_by_intake.sql"), "intake_code")

    jan = rows[("2026-01",)]
    assert jan["expected_kes"] == Decimal("200000.00")
    assert jan["collected_kes"] == Decimal("199999.51")  # 100,000 + 775.19 x 129
    assert jan["outstanding_kes"] == 0  # 0.49 KES short is currency rounding
    may = rows[("2026-05",)]
    assert may["expected_kes"] == Decimal("210000.00")  # Cate applied after the rename
    assert may["collected_kes"] == Decimal("210000.00")  # Dan's payment and refund cancel out
    assert may["kept_from_withdrawals_kes"] == 0
    assert rows[("2026-03",)]["expected_kes"] == 0  # Brian was admitted, not enrolled


def test_q4_time_to_convert(loaded):
    rows = keyed(query(loaded, "q4_time_to_convert_by_program.sql"), "program_name")

    ds = rows[("Data Science",)]
    assert ds["people_lead_to_application"] == 2  # Ann 9 days, Gary 4 days
    assert ds["median_lead_to_application_days"] == 6.5
    assert ds["median_application_to_payment_days"] == 11  # Ann
    assert ds["median_lead_to_payment_days"] == 20

    se = rows[("Full-Stack Software Engineering",)]
    assert se["people_lead_to_application"] == 2  # Brian 5 days, Cate 17 days
    assert se["median_lead_to_application_days"] == 11
    assert se["p90_lead_to_application_days"] == pytest.approx(15.8)
    assert "Cybersecurity" not in {k[0] for k in rows}  # Dan's applied date was blanked


def test_q5_duplicate_leads(loaded):
    rows = query(loaded, "q5_duplicate_leads.sql")

    assert [(r["email"], r["lead_id"], r["keep"]) for r in rows] == [
        ("ann.otieno@mail.example", "L-002", True),  # updated 2026-01-06, the newest
        ("ann.otieno@mail.example", "L-001", False),
    ]


def test_q2_from_the_mart_matches_the_base_query(loaded):
    base = query(loaded, "q2_cost_per_lead_and_enrolled.sql")
    tuned = query(loaded, "q2_cost_per_lead_and_enrolled_mart.sql")

    assert tuned == base
