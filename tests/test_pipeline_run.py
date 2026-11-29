from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

from funnel_etl import cli
from funnel_etl.extract import SourceSchemaError
from funnel_etl.pipeline import run_pipeline
from helpers import fixture_config

REPO = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 11, 20)


@pytest.fixture
def config():
    return fixture_config()


@pytest.fixture
def data_dir(tmp_path, config):
    """One valid row per source, enough to exercise the run lifecycle."""
    rows = {
        "leads": "L-1,a@b.example,0712345678,Ann B,Data Science,,Organic,"
        "2026-01-01,2026-01-02 10:00:00",
        "applications": "APP-1,L-1,a@b.example,Data Science,2026-03,Applied,2026-02-01,",
        "payments": "T-1,a@b.example,APP-1,50000,KES,2026-02-10,payment",
        "campaigns": "Facebook - Data Science,Facebook,2026-01,KES 1000,KES",
        "program_fees": "Data Science,2025-01-01,200000",
        "intakes": "2026-03,2026-03-09",
    }
    for name, source in config.sources.items():
        (tmp_path / source.file).write_text(",".join(source.columns) + "\n" + rows[name] + "\n")
    return tmp_path


def run_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM ops.pipeline_run WHERE run_id = :r"), {"r": run_id}
        ).one()


def latest_run(engine):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT * FROM ops.pipeline_run ORDER BY started_at DESC LIMIT 1")
        ).one()


@pytest.mark.integration
def test_successful_run_is_recorded_with_counts(engine, config, data_dir):
    run_id = run_pipeline(engine, config, data_dir, AS_OF).run_id

    run = run_row(engine, run_id)
    assert run.status == "success"
    assert run.finished_at is not None
    assert run.error_message is None
    assert run.step_counts["extract"]["leads"] == {"rows_in": 1, "rows_out": 1}


@pytest.mark.integration
def test_failed_run_is_recorded_and_leaves_no_partial_data(engine, config, data_dir):
    (data_dir / "payments.csv").write_text("wrong,header\n1,2\n")

    with pytest.raises(SourceSchemaError):
        run_pipeline(engine, config, data_dir, AS_OF)

    run = latest_run(engine)
    assert run.status == "failed"
    assert "expected columns" in run.error_message
    with engine.connect() as conn:
        landed = conn.execute(
            text("SELECT count(*) FROM raw.leads WHERE run_id = :r"), {"r": run.run_id}
        ).scalar_one()
    assert landed == 0  # leads were extracted before payments failed, then rolled back


class FakeEngine:
    def dispose(self):
        pass


def test_cli_returns_1_when_the_run_fails(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("source missing")

    sent = []
    monkeypatch.setenv("PSEUDONYM_KEY", "test-key")  # do not depend on a local .env
    monkeypatch.setattr(cli, "run_pipeline", boom)
    monkeypatch.setattr(cli, "make_engine", lambda url: FakeEngine())
    monkeypatch.setattr(cli.Alerter, "send", lambda self, subject, body: sent.append(body))

    assert cli.main(["run"]) == 1
    assert "source missing" in sent[0]  # the failure was alerted


def test_cli_rejects_unknown_trigger():
    with pytest.raises(SystemExit):
        cli.main(["run", "--trigger", "whenever"])


def test_cli_refuses_to_run_without_a_pseudonym_key(monkeypatch):
    sent = []
    monkeypatch.setenv("PSEUDONYM_KEY", "")
    monkeypatch.setattr(cli, "make_engine", lambda url: FakeEngine())
    monkeypatch.setattr(cli.Alerter, "send", lambda self, subject, body: sent.append(body))

    assert cli.main(["run"]) == 1
    assert "PSEUDONYM_KEY must be set" in sent[0]
