"""Pipeline orchestration: run every step for one run, all-or-nothing."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import Engine

from funnel_etl.config import PipelineConfig
from funnel_etl.extract import extract_source
from funnel_etl.runs import finish_run, start_run


def run_pipeline(
    engine: Engine,
    config: PipelineConfig,
    data_dir: Path,
    as_of: date,
    trigger: str = "manual",
) -> str:
    """Run the pipeline once and return the run id.

    All steps share one transaction: if any step fails, nothing from this run is kept,
    the run is marked failed with the error, and the error is raised again.
    """
    run_id = start_run(engine, trigger, as_of)
    step_counts: dict = {"extract": {}}
    try:
        with engine.begin() as conn:
            for name, source in config.sources.items():
                result = extract_source(conn, name, source, data_dir, run_id)
                step_counts["extract"][name] = {
                    "rows_in": result.rows_read,
                    "rows_out": result.rows_inserted,
                }
    except Exception as exc:
        finish_run(engine, run_id, step_counts, error=exc)
        raise
    finish_run(engine, run_id, step_counts)
    return run_id
