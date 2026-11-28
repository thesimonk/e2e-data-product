"""Pipeline run tracking in ops.pipeline_run. The dashboard reads this table for run status."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date

from sqlalchemy import Engine, text

from funnel_etl.log import log_event, set_run_id

TRIGGERS = ("manual", "schedule", "backfill")


def start_run(engine: Engine, trigger: str, as_of: date) -> str:
    if trigger not in TRIGGERS:
        raise ValueError(f"trigger must be one of {TRIGGERS}")
    run_id = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.pipeline_run (run_id, trigger, as_of_date, status) "
                "VALUES (:run_id, :trigger, :as_of, 'running')"
            ),
            {"run_id": run_id, "trigger": trigger, "as_of": as_of},
        )
    set_run_id(run_id)
    log_event("run started", trigger=trigger, as_of_date=as_of.isoformat())
    return run_id


def finish_run(
    engine: Engine, run_id: str, step_counts: dict, error: BaseException | None = None
) -> None:
    """Mark the run finished, in its own transaction so failures survive the run's rollback."""
    status = "failed" if error else "success"
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE ops.pipeline_run SET status = :status, finished_at = now(), "
                "step_counts = CAST(:counts AS jsonb), error_message = :error "
                "WHERE run_id = :run_id"
            ),
            {
                "status": status,
                "counts": json.dumps(step_counts),
                "error": f"{type(error).__name__}: {error}" if error else None,
                "run_id": run_id,
            },
        )
    level = logging.ERROR if error else logging.INFO
    log_event(f"run {status}", level=level, status=status, error=str(error) if error else None)
    set_run_id(None)
