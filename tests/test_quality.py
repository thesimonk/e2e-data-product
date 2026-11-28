import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from funnel_etl import alerts
from funnel_etl.alerts import Alerter
from funnel_etl.config import load_config
from funnel_etl.pipeline import run_pipeline
from funnel_etl.quality import DataQualityError, reject_share_checks
from funnel_etl.settings import Settings
from helpers import fixture_config

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "small"
AS_OF = date(2026, 11, 20)


# ---------------------------------------------------------------- reconciliation (unit)


def by_name(results):
    return {r.check.name: r for r in results}


def test_reconciliation_passes_when_every_row_is_accounted_for():
    counts = {"transform": {"payments": {"rows_in": 100, "rows_out": 95, "rows_rejected": 5}}}

    results = by_name(reject_share_checks(counts, max_share=0.10))

    assert results["row_count.payments_in_equals_out_plus_rejected"].passed
    assert results["row_count.payments_reject_share"].observed == 0.05
    assert results["row_count.payments_reject_share"].passed


def test_reconciliation_fails_on_lost_rows_and_on_too_many_rejects():
    counts = {"transform": {"leads": {"rows_in": 100, "rows_out": 70, "rows_rejected": 20}}}

    results = by_name(reject_share_checks(counts, max_share=0.10))

    assert results["row_count.leads_in_equals_out_plus_rejected"].observed == 10
    assert not results["row_count.leads_in_equals_out_plus_rejected"].passed
    assert not results["row_count.leads_reject_share"].passed  # 20% > 10%


# ---------------------------------------------------------------- critical failure (integration)


@pytest.mark.integration
def test_stale_data_fails_the_run_and_leaves_the_warehouse_untouched(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)
    strict = load_config(REPO / "config" / "pipeline.yaml")  # 14-day freshness limit
    strict = strict.model_copy(
        update={"thresholds": strict.thresholds.model_copy(update={"max_reject_share": 1.0})}
    )

    with pytest.raises(DataQualityError, match="freshness"):
        run_pipeline(clean_engine, strict, tmp_path, AS_OF)  # fixture data ends mid-2026

    with clean_engine.connect() as conn:
        run = conn.execute(text("SELECT status, error_message FROM ops.pipeline_run")).one()
        failed = conn.execute(
            text("SELECT check_name FROM ops.dq_result WHERE NOT passed AND severity = 'critical'")
        ).scalars()
        loaded = conn.execute(text("SELECT count(*) FROM dw.fct_lead")).scalar_one()
    assert run.status == "failed"
    assert "freshness" in run.error_message
    assert set(failed) == {
        "freshness.fct_lead",
        "freshness.fct_application",
        "freshness.fct_payment",
    }
    assert loaded == 0  # rolled back: the dashboard keeps the last good load


@pytest.mark.integration
def test_successful_run_records_every_check_and_warnings(clean_engine, tmp_path):
    for csv in FIXTURE.glob("*.csv"):
        shutil.copy(csv, tmp_path / csv.name)

    result = run_pipeline(clean_engine, fixture_config(), tmp_path, AS_OF)

    with clean_engine.connect() as conn:
        recorded = conn.execute(
            text("SELECT count(*) FROM ops.dq_result WHERE run_id = :r"), {"r": result.run_id}
        ).scalar_one()
        types = set(conn.execute(text("SELECT DISTINCT check_type FROM ops.dq_result")).scalars())
    assert recorded == len(result.checks)
    assert {
        "not_null",
        "unique",
        "relationship",
        "accepted_values",
        "row_count",
        "freshness",
    } <= types
    warnings = {w.check.name: w.observed for w in result.warnings}
    assert warnings["custom.campaign_months_missing"] > 0  # Facebook DS has no Feb-May 2026 rows
    assert warnings["custom.applications_date_blanked"] == 1  # APP-5


# ---------------------------------------------------------------- alerts (unit)


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_alert_without_channels_is_only_logged(caplog):
    assert Alerter(settings()).send("Run failed", "boom") == ["log"]
    assert "ALERT Run failed" in caplog.text


def test_alert_posts_to_slack_webhook(monkeypatch):
    sent = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"ok"

    def fake_urlopen(request, timeout):
        sent["url"] = request.full_url
        sent["payload"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_urlopen)
    hook = "https://hooks.slack.example/services/T/B/X"

    delivered = Alerter(settings(slack_webhook_url=SecretStr(hook))).send("Run failed", "boom")

    assert delivered == ["log", "slack"]
    assert sent["url"] == hook
    assert sent["payload"]["text"] == "*Run failed*\nboom"


def test_alert_sends_email(monkeypatch):
    messages = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            messages.append(message)

    monkeypatch.setattr(alerts.smtplib, "SMTP", FakeSMTP)

    delivered = Alerter(settings(smtp_host="smtp.example", alert_email_to="bi@x.example")).send(
        "Run failed", "boom"
    )

    assert delivered == ["log", "email"]
    assert messages[0]["To"] == "bi@x.example"
    assert messages[0]["Subject"] == "Run failed"


def test_broken_alert_channel_does_not_raise(monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", broken)
    alerter = Alerter(settings(slack_webhook_url=SecretStr("https://hooks.slack.example/x")))

    assert alerter.send("Run failed", "boom") == ["log"]
