import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from pydantic import SecretStr

from funnel_app.app import create_app
from funnel_app.auth import User, check_password, parse_users
from funnel_etl.pipeline import run_pipeline
from funnel_etl.settings import Settings
from helpers import fixture_config

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "small"
USERS = "director:admissions:pw-admissions,cfo:finance:pw-finance"


# ---------------------------------------------------------------- auth rules (unit)


def test_parse_users_and_check_password():
    users = parse_users(USERS)

    assert check_password(users, "cfo", "pw-finance") == User("cfo", "finance")
    assert check_password(users, "cfo", "wrong") is None
    assert check_password(users, "nobody", "") is None  # unknown user, empty password


def test_unknown_role_is_refused():
    with pytest.raises(ValueError, match="unknown role"):
        parse_users("eve:superuser:pw")


def test_only_finance_and_admin_see_revenue():
    assert User("cfo", "finance").can_view("revenue")
    assert User("root", "admin").can_view("revenue")
    assert not User("director", "admissions").can_view("revenue")
    assert not User("mo", "marketing").can_view("revenue")
    assert User("director", "admissions").can_view("funnel")


# ---------------------------------------------------------------- web app (integration)


@pytest.fixture
def loaded(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    run_pipeline(clean_engine, fixture_config(), tmp_path, date(2026, 11, 20))
    return clean_engine


def make_client(engine, auth_mode="local"):
    settings = Settings(
        _env_file=None,
        flask_secret_key=SecretStr("test-secret"),
        app_users=SecretStr(USERS),
        auth_mode=auth_mode,
    )
    return create_app(settings, engine).test_client()


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password})


def tab_values(client, **kwargs):
    layout = json.dumps(client.get("/_dash-layout", **kwargs).get_json())
    return {
        key
        for key in ("funnel", "marketing", "revenue", "timing", "quality")
        if f'"value": "{key}"' in layout
    }


@pytest.mark.integration
def test_pages_require_sign_in(loaded):
    client = make_client(loaded)

    page = client.get("/")
    assert page.status_code == 302 and page.location.endswith("/login")
    assert client.post("/_dash-update-component", json={}).status_code == 401
    assert client.get("/healthz").status_code == 200


@pytest.mark.integration
def test_wrong_password_is_refused(loaded):
    client = make_client(loaded)

    response = login(client, "cfo", "nope")
    assert response.status_code == 200
    assert b"Wrong username or password" in response.data
    assert client.get("/").status_code == 302


@pytest.mark.integration
def test_tabs_follow_the_role(loaded):
    admissions = make_client(loaded)
    login(admissions, "director", "pw-admissions")
    finance = make_client(loaded)
    login(finance, "cfo", "pw-finance")

    assert "revenue" not in tab_values(admissions)
    assert {"funnel", "marketing", "revenue"} <= tab_values(finance)


@pytest.mark.integration
def test_single_sign_on_headers(loaded):
    client = make_client(loaded, auth_mode="header")

    assert client.get("/").status_code == 302  # no proxy headers: not signed in
    finance = {"X-Auth-Request-Email": "cfo@x.example", "X-Auth-Request-Groups": "bi-finance"}
    assert "revenue" in tab_values(client, headers=finance)
    staff = {"X-Auth-Request-Email": "staff@x.example", "X-Auth-Request-Groups": "staff"}
    assert "revenue" not in tab_values(client, headers=staff)


@pytest.mark.integration
def test_status_banner_shows_last_refresh(loaded):
    client = make_client(loaded)
    login(client, "director", "pw-admissions")

    layout = json.dumps(client.get("/_dash-layout").get_json())
    assert "Data last refreshed" in layout
    assert "Latest pipeline run succeeded" in layout
