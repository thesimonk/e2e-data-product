"""Privacy and access control: pseudonymous tokens, analyst and finance roles, logged
re-identification (sql/ddl/008_access.sql, docs/governance.md)."""

import shutil
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from funnel_etl.identity import person_token
from funnel_etl.pipeline import DEV_PSEUDONYM_KEY, run_pipeline
from helpers import fixture_config

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "small"
ANN = "email:ann.otieno@mail.example"


def test_token_is_stable_keyed_and_not_a_plain_hash():
    import hashlib

    token = person_token(ANN, "key-1")

    assert token == person_token(ANN, "key-1")  # same person, same token: joins still work
    assert token != person_token(ANN, "key-2")  # depends on the secret key
    assert token != hashlib.sha256(ANN.encode()).hexdigest()  # not guessable from the email


@pytest.fixture
def loaded(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    run_pipeline(clean_engine, fixture_config(), tmp_path, date(2026, 11, 20))
    return clean_engine


def as_role(engine, role, sql, **params):
    with engine.connect() as conn:
        conn.execute(text(f"SET LOCAL ROLE {role}"))
        try:
            return conn.execute(text(sql), params).all()
        finally:
            conn.rollback()


@pytest.mark.integration
def test_analyst_sees_tokens_not_contacts(loaded):
    rows = as_role(loaded, "analyst", "SELECT * FROM analyst.leads WHERE lead_id = 'L-001'")

    assert rows[0].person_token == person_token(ANN, DEV_PSEUDONYM_KEY)
    assert "email" not in rows[0]._fields and "full_name" not in rows[0]._fields
    funnel = as_role(loaded, "analyst", "SELECT sum(leads) FROM mart.lead_funnel_daily")
    assert funnel[0][0] == 7


@pytest.mark.integration
@pytest.mark.parametrize(
    "role, sql",
    [
        ("analyst", "SELECT email FROM dw.dim_person"),  # personal data
        ("analyst", "SELECT * FROM raw.leads"),
        ("analyst", "SELECT * FROM analyst.payments"),  # finance only
        ("analyst", "SELECT * FROM mart.payment_daily"),
        ("finance_analyst", "SELECT email FROM dw.dim_person"),
        ("analyst", "SELECT * FROM ops.reidentify('x', 'curiosity only')"),
    ],
)
def test_roles_are_refused_outside_their_scope(loaded, role, sql):
    with pytest.raises((ProgrammingError, DBAPIError), match="permission denied"):
        as_role(loaded, role, sql)


@pytest.mark.integration
def test_finance_sees_payments(loaded):
    rows = as_role(loaded, "finance_analyst", "SELECT sum(amount_kes) FROM analyst.payments")

    assert float(rows[0][0]) == 409999.51


@pytest.mark.integration
def test_reidentification_is_logged(loaded):
    token = person_token(ANN, DEV_PSEUDONYM_KEY)

    rows = as_role(
        loaded,
        "data_protection_officer",
        "SELECT * FROM ops.reidentify(:t, 'Erasure request ER-2026-014')",
        t=token,
    )
    assert rows[0].email == "ann.otieno@mail.example"
    # as_role rolls back, so call again in a committed transaction to check the log row
    with loaded.begin() as conn:
        conn.execute(text("SET LOCAL ROLE data_protection_officer"))
        conn.execute(
            text("SELECT * FROM ops.reidentify(:t, 'Erasure request ER-2026-014')"), {"t": token}
        )
    with loaded.connect() as conn:
        log = conn.execute(text("SELECT person_token, reason FROM ops.reidentification_log")).all()
    assert log == [(token, "Erasure request ER-2026-014")]


@pytest.mark.integration
def test_reidentification_needs_a_reason(loaded):
    with pytest.raises(DBAPIError, match="ck_reidentification_log_reason"):
        as_role(loaded, "data_protection_officer", "SELECT * FROM ops.reidentify('x', 'why')")
