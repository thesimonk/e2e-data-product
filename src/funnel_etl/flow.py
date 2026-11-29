"""Scheduled run with Prefect: weekly, with retries for transient failures only.

    python -m funnel_etl.flow            # serve the weekly schedule (long-running process)
    python -m funnel_etl.flow --now      # run once, with the same retry and alert policy

Retry policy: up to 3 attempts, waiting 2 then 10 minutes. Only failures that a retry can fix are
retried (database unreachable, a file still being copied). A critical data-quality failure or a
wrong file header fails at once: retrying would fail the same way and alert three times.
One alert is sent, when the last attempt fails.
"""

from __future__ import annotations

import argparse

from prefect import flow, task
from prefect.client.schemas.objects import TaskRun
from prefect.schedules import Cron
from prefect.states import State

from funnel_etl.alerts import Alerter
from funnel_etl.cli import execute_run
from funnel_etl.extract import SourceSchemaError
from funnel_etl.log import configure_logging
from funnel_etl.quality import DataQualityError
from funnel_etl.settings import Settings

SCHEDULE = "0 6 * * 1"  # Mondays 06:00, before the weekly leadership review
TIMEZONE = "Africa/Nairobi"
WEEKLY = Cron(SCHEDULE, timezone=TIMEZONE)
RETRY_DELAYS_SECONDS = [120, 600]
NOT_RETRYABLE = (DataQualityError, SourceSchemaError)


def is_retryable(task: object, task_run: TaskRun, state: State) -> bool:
    """Prefect retry condition: retry unless the error is a data problem."""
    try:
        state.result()
    except NOT_RETRYABLE:
        return False
    except Exception:
        return True
    return False


@task(
    retries=len(RETRY_DELAYS_SECONDS),
    retry_delay_seconds=RETRY_DELAYS_SECONDS,
    retry_condition_fn=is_retryable,
)
def run_pipeline_task(trigger: str) -> str:
    """One attempt. Alerting is left to the flow so a retried failure alerts only once."""
    return execute_run(Settings(), trigger, alert=False).run_id


@flow(name="admissions-weekly")
def admissions_pipeline(trigger: str = "schedule") -> str:
    settings = Settings()
    configure_logging(settings.log_level)
    try:
        return run_pipeline_task(trigger)
    except Exception as exc:
        Alerter(settings).send(
            "Admissions pipeline run failed",
            f"Trigger: {trigger}\nAs-of date: {settings.today}\n"
            f"Error after retries: {type(exc).__name__}: {exc}\n"
            "The dashboard still shows the last successful load. Details: ops.pipeline_run, "
            "ops.dq_result and the run log.",
        )
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve or run the scheduled pipeline")
    parser.add_argument("--now", action="store_true", help="run once instead of serving")
    args = parser.parse_args()
    if args.now:
        admissions_pipeline(trigger="manual")
    else:
        admissions_pipeline.serve(name="weekly", schedule=WEEKLY)


if __name__ == "__main__":
    main()
