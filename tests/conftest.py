"""Shared fixtures. Integration tests need PostgreSQL; start one with `make test-db`.

Each test session creates a fresh, uniquely named database and drops it at the end,
so tests never touch real data and can run in parallel with a running stack.
"""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from funnel_etl.db import apply_ddl

ADMIN_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://postgres:test@localhost:55432/postgres"
)


@pytest.fixture(scope="session")
def engine():
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect():
            pass
    except OperationalError:
        pytest.skip("PostgreSQL not reachable; run `make test-db` for integration tests")

    db_name = f"test_{uuid.uuid4().hex[:12]}"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    test_engine = create_engine(make_url(ADMIN_URL).set(database=db_name))
    apply_ddl(test_engine)
    yield test_engine

    test_engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{db_name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def clean_engine(engine):
    """The session database emptied of all data, for tests that assert exact table contents.
    DDL is re-applied afterwards to restore its seed rows (dim_date, Unattributed campaign)."""
    with engine.begin() as conn:
        tables = conn.execute(
            text(
                "SELECT string_agg(format('%I.%I', schemaname, tablename), ', ') FROM pg_tables "
                "WHERE schemaname IN ('raw', 'staging', 'dw', 'ops')"
            )
        ).scalar_one()
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    apply_ddl(engine)
    return engine


@pytest.fixture
def run_id(engine):
    """A pipeline run row, needed because raw and ops tables reference ops.pipeline_run."""
    rid = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.pipeline_run (run_id, trigger, as_of_date, status) "
                "VALUES (:rid, 'manual', '2026-11-20', 'running')"
            ),
            {"rid": rid},
        )
    return rid
