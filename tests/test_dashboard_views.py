"""Dashboard data-access layer and views on the small fixture. The dashboard must show the same
numbers as the reference queries in sql/queries."""

import json
import shutil
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from flask_caching import Cache
from pydantic import SecretStr
from sqlalchemy import text

from funnel_app.app import create_app
from funnel_app.data import DataAccess, Filters
from funnel_etl.pipeline import run_pipeline
from funnel_etl.settings import Settings
from helpers import fixture_config

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "small"
USERS = "director:admissions:pw-a,cfo:finance:pw-f"

pytestmark = pytest.mark.integration


@pytest.fixture
def loaded(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    run_pipeline(clean_engine, fixture_config(), tmp_path, date(2026, 11, 20))
    return clean_engine


@pytest.fixture
def data(loaded):
    from flask import Flask

    return DataAccess(loaded, Cache(Flask(__name__), config={"CACHE_TYPE": "SimpleCache"}))


def reference(engine, name):
    with engine.connect() as conn:
        return [
            dict(r._mapping) for r in conn.execute(text((REPO / "sql/queries" / name).read_text()))
        ]


def test_funnel_matches_reference_query(data, loaded):
    df = data.funnel(Filters())
    names = dict(
        zip(data.programs()["program_lineage"], data.programs()["program_name"], strict=True)
    )
    dashboard = {
        (r.intake_code, names[r.program_lineage]): (r.leads, r.applications, r.admitted, r.paid)
        for r in df[df["level"] == "intake_program"].itertuples()
    }
    q1 = {
        (r["intake_code"], r["program_name"]): (
            r["leads"],
            r["applications"],
            r["admitted"],
            r["paid"],
        )
        for r in reference(loaded, "q1_funnel_by_intake_program.sql")
    }

    assert dashboard == q1


def test_funnel_totals_and_channels(data):
    df = data.funnel(Filters())
    total = df[df["level"] == "total"].iloc[0]
    channels = df[df["level"] == "channel"].set_index("channel_name")

    # Ann is interested in two intakes and counts in each: 7 leads, 6 people
    assert (total.leads, total.applications, total.admitted, total.paid) == (7, 6, 4, 2)
    assert channels.loc["No lead record", "applications"] == 1  # Hope: unknown lead id
    assert channels.loc["Facebook", "paid"] == 1  # Ann


def test_funnel_filters(data):
    may = data.funnel(Filters(intakes=("2026-05",))).query("level == 'total'").iloc[0]
    assert (may.leads, may.applications, may.paid) == (2, 2, 1)  # Cate, Dan

    early = Filters(date_from=date(2025, 12, 1), date_to=date(2025, 12, 31))
    dec = data.funnel(early).query("level == 'total'").iloc[0]
    assert (dec.leads, dec.applications) == (1, 1)  # only Ann's first lead and application

    nothing = data.funnel(Filters(intakes=("2030-01",)))
    assert nothing.query("level == 'total'")[["leads", "applications"]].sum().sum() == 0


# ---------------------------------------------------------------- through the web app


def client_for(engine, user, password):
    settings = Settings(_env_file=None, flask_secret_key=SecretStr("s"), app_users=SecretStr(USERS))
    client = create_app(settings, engine).test_client()
    client.post("/login", data={"username": user, "password": password})
    return client


def render_tab(client, tab):
    payload = {
        "output": "view.children",
        "outputs": {"id": "view", "property": "children"},
        "inputs": [
            {"id": "tabs", "property": "value", "value": tab},
            {"id": "filter-intake", "property": "value", "value": None},
            {"id": "filter-program", "property": "value", "value": None},
            {"id": "filter-dates", "property": "start_date", "value": None},
            {"id": "filter-dates", "property": "end_date", "value": None},
        ],
        "changedPropIds": ["tabs.value"],
    }
    response = client.post("/_dash-update-component", json=payload)
    assert response.status_code == 200
    return json.dumps(response.get_json())


def test_funnel_tab_renders(loaded):
    body = render_tab(client_for(loaded, "director", "pw-a"), "funnel")

    assert "Admissions funnel (people)" in body
    assert "By intake and program" in body


def test_revenue_tab_refused_for_admissions_role(loaded):
    body = render_tab(client_for(loaded, "director", "pw-a"), "revenue")

    assert "You do not have access to this view" in body


def test_marketing_matches_reference_query(data, loaded):
    df = data.marketing(Filters())
    q2 = reference(loaded, "q2_cost_per_lead_and_enrolled.sql")

    assert len(df) == len(q2)
    for row, ref in zip(df.itertuples(), q2, strict=True):
        assert (row.channel_name, row.month_start) == (ref["channel_name"], ref["month_start"])
        assert (row.spend_kes, row.leads, row.enrolled) == (
            ref["spend_kes"],
            ref["leads"],
            ref["enrolled"],
        )
        for mine, theirs in [
            (row.cost_per_lead_kes, ref["cost_per_lead_kes"]),
            (row.rolling_3m_cost_per_enrolled_kes, ref["rolling_3m_cost_per_enrolled_kes"]),
        ]:
            assert (pd.isna(mine) and theirs is None) or round(mine, 2) == theirs


def test_marketing_program_filter_drops_brand_spend(data):
    ds = data.marketing(Filters(programs=("data-science",)))
    facebook = ds[ds["channel_name"] == "Facebook"].set_index("month_start")

    # all Facebook spend in the fixture is the Data Science campaign, so nothing changes there
    assert facebook["spend_kes"].sum() == 50500 + 52245
    cyber = data.marketing(Filters(programs=("cybersecurity",)))
    assert cyber["spend_kes"].sum() == 0  # no Cybersecurity campaign spend in the fixture


def test_marketing_date_range_keeps_earlier_months_in_rolling_figure(data):
    jan = data.marketing(Filters(date_from=date(2026, 1, 1), date_to=date(2026, 1, 31)))
    facebook = jan[jan["channel_name"] == "Facebook"].iloc[0]

    assert str(facebook["month_start"])[:7] == "2026-01"
    assert round(facebook["rolling_3m_cost_per_lead_kes"], 2) == 51372.50  # Dec + Jan spend / 2


def test_marketing_tab_renders(loaded):
    body = render_tab(client_for(loaded, "director", "pw-a"), "marketing")

    assert "Cost per lead by channel (3-month rolling)" in body
    assert "The intake filter does not apply here" in body


def test_revenue_matches_reference_query(data, loaded):
    df = data.revenue_by_intake(Filters()).set_index("intake_code")
    q3 = {r["intake_code"]: r for r in reference(loaded, "q3_revenue_vs_expected_by_intake.sql")}

    assert set(df.index) == set(q3)
    for intake, ref in q3.items():
        for column in (
            "enrolled",
            "expected_kes",
            "collected_kes",
            "outstanding_kes",
            "kept_from_withdrawals_kes",
        ):
            assert abs(float(df.loc[intake, column]) - float(ref[column])) < 0.005, (
                intake,
                column,
            )


def test_cash_by_month_respects_dates(data):
    all_months = data.cash_by_month(Filters())
    may = data.cash_by_month(Filters(date_from=date(2026, 5, 1), date_to=date(2026, 5, 31)))

    assert all_months["net_kes"].sum() == data.revenue_by_intake(Filters())["collected_kes"].sum()
    assert list(may["refunded_kes"]) == [-50000]  # Dan's refund on 2 May
    assert list(may["paid_kes"]) == [0]


def test_revenue_tab_renders_for_finance(loaded):
    body = render_tab(client_for(loaded, "cfo", "pw-f"), "revenue")

    assert "Collected versus outstanding fees by intake (KES)" in body
    assert "Cash received per month" in body


def test_timing_matches_reference_query(data, loaded):
    df = data.timing(Filters()).set_index(["program_name", "step"])
    for ref in reference(loaded, "q4_time_to_convert_by_program.sql"):
        name = ref["program_name"]
        mine = df.loc[(name, "Lead to application"), "median_days"]
        theirs = ref["median_lead_to_application_days"]
        assert (pd.isna(mine) and theirs is None) or mine == theirs
        assert df.loc[(name, "Lead to first payment"), "people"] == ref["people_lead_to_payment"]


def test_quality_view_counts_rejects_without_showing_rows(data, loaded):
    rejects = data.rejects_summary().set_index(["source_name", "reason_code"])["rows_rejected"]
    assert rejects.to_dict() == {
        ("leads", "UNKNOWN_PROGRAM"): 1,
        ("payments", "DUPLICATE_ROW"): 1,
        ("payments", "UNKNOWN_STUDENT"): 1,
    }
    checks = data.quality_checks()
    assert set(checks.loc[~checks["passed"], "severity"]) == {"warning"}

    body = render_tab(client_for(loaded, "director", "pw-a"), "quality")
    assert "Rows set aside by the latest successful run" in body
    assert "faith.achieng" not in body  # the rejected lead's email is never shown


def test_every_tab_renders_for_admin(loaded, tmp_path):
    settings = Settings(
        _env_file=None, flask_secret_key=SecretStr("s"), app_users=SecretStr("root:admin:pw")
    )
    client = create_app(settings, loaded).test_client()
    client.post("/login", data={"username": "root", "password": "pw"})
    for tab in ("funnel", "marketing", "revenue", "timing", "quality"):
        assert "You do not have access" not in render_tab(client, tab)


def test_filters_with_no_data_show_the_empty_message(loaded):
    client = client_for(loaded, "cfo", "pw-f")
    for tab in ("funnel", "marketing", "revenue", "timing"):
        payload_body = render_tab_with(client, tab, intakes=["2030-01"], start="2030-01-01")
        assert "No data for these filters" in payload_body, tab


def render_tab_with(client, tab, intakes=None, start=None):
    payload = {
        "output": "view.children",
        "outputs": {"id": "view", "property": "children"},
        "inputs": [
            {"id": "tabs", "property": "value", "value": tab},
            {"id": "filter-intake", "property": "value", "value": intakes},
            {"id": "filter-program", "property": "value", "value": None},
            {"id": "filter-dates", "property": "start_date", "value": start},
            {"id": "filter-dates", "property": "end_date", "value": None},
        ],
        "changedPropIds": ["filter-intake.value"],
    }
    return json.dumps(client.post("/_dash-update-component", json=payload).get_json())
