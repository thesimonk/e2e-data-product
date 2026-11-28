"""Dashboard data-access layer and views on the small fixture. The dashboard must show the same
numbers as the reference queries in sql/queries."""

import json
import shutil
from datetime import date
from pathlib import Path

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

    assert (total.leads, total.applications, total.admitted, total.paid) == (6, 6, 4, 2)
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
