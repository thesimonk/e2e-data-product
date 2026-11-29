"""The scheduled flow: retry policy and single alert. The pipeline itself is replaced by a stub."""

import pytest
from prefect.testing.utilities import prefect_test_harness

from funnel_etl import flow as flow_module
from funnel_etl.extract import SourceSchemaError
from funnel_etl.quality import DataQualityError


@pytest.fixture(scope="module", autouse=True)
def prefect_harness():
    with prefect_test_harness():
        yield


@pytest.fixture
def no_wait(monkeypatch):
    """Keep the retry policy but drop the waits so tests are fast."""
    monkeypatch.setattr(flow_module.run_pipeline_task, "retry_delay_seconds", [0, 0])


@pytest.fixture
def alerts(monkeypatch):
    sent = []
    monkeypatch.setattr(flow_module.Alerter, "send", lambda self, subject, body: sent.append(body))
    return sent


def fake_run(monkeypatch, outcomes):
    """execute_run stub: raises or returns each outcome in turn and counts attempts."""
    attempts = []

    class Result:
        run_id = "run-1"

    def execute_run(settings, trigger, alert):
        attempts.append(alert)
        outcome = outcomes[len(attempts) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return Result()

    monkeypatch.setattr(flow_module, "execute_run", execute_run)
    return attempts


def test_transient_failure_is_retried_then_succeeds(monkeypatch, no_wait, alerts):
    attempts = fake_run(monkeypatch, [OSError("db down"), OSError("db down"), "ok"])

    assert flow_module.admissions_pipeline() == "run-1"
    assert len(attempts) == 3
    assert attempts == [False, False, False]  # attempts never alert themselves
    assert alerts == []


def test_persistent_failure_alerts_once_after_last_retry(monkeypatch, no_wait, alerts):
    attempts = fake_run(monkeypatch, [OSError("db down")] * 3)

    with pytest.raises(OSError):
        flow_module.admissions_pipeline()
    assert len(attempts) == 3
    assert len(alerts) == 1
    assert "db down" in alerts[0]


@pytest.mark.parametrize(
    "error", [DataQualityError([]), SourceSchemaError("leads.csv: expected columns")]
)
def test_data_problems_are_not_retried(monkeypatch, no_wait, alerts, error):
    attempts = fake_run(monkeypatch, [error, "ok", "ok"])

    with pytest.raises(type(error)):
        flow_module.admissions_pipeline()
    assert len(attempts) == 1
    assert len(alerts) == 1


def test_schedule_is_monday_morning_nairobi_time():
    assert flow_module.WEEKLY.cron == "0 6 * * 1"
    assert flow_module.WEEKLY.timezone == "Africa/Nairobi"


def test_main_serves_the_weekly_schedule(monkeypatch):
    served = {}
    monkeypatch.setattr(
        type(flow_module.admissions_pipeline), "serve", lambda self, **kw: served.update(kw)
    )
    monkeypatch.setattr("sys.argv", ["flow"])

    flow_module.main()  # the real call path used by the scheduler container

    assert served == {"name": "weekly", "schedule": flow_module.WEEKLY}
