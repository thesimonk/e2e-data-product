"""Command-line entry point: `funnel-etl init-db` and `funnel-etl run`."""

from __future__ import annotations

import argparse
import logging
import sys

from funnel_etl.alerts import Alerter
from funnel_etl.config import load_config
from funnel_etl.db import apply_ddl, make_engine
from funnel_etl.log import configure_logging, log_event
from funnel_etl.pipeline import RunResult, run_pipeline
from funnel_etl.runs import TRIGGERS
from funnel_etl.settings import Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="funnel-etl", description="Admissions funnel pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="create or update warehouse tables (safe to repeat)")
    run = commands.add_parser("run", help="run the pipeline once")
    run.add_argument("--trigger", choices=TRIGGERS, default="manual")
    return parser


def execute_run(settings: Settings, trigger: str = "manual", alert: bool = True) -> RunResult:
    """Run the pipeline and alert on any failure, including an unreachable database.

    Shared by the CLI and the scheduled flow (which passes alert=False and alerts once after
    its retries). Raises the original error after alerting.
    """
    engine = make_engine(settings.database_url)
    try:
        key = settings.pseudonym_key.get_secret_value()
        if not key:
            raise RuntimeError("PSEUDONYM_KEY must be set")
        config = load_config(settings.pipeline_config)
        result = run_pipeline(
            engine, config, settings.data_dir, settings.today, trigger, pseudonym_key=key
        )
    except Exception as exc:
        if not alert:
            raise
        Alerter(settings).send(
            "Admissions pipeline run failed",
            f"Trigger: {trigger}\nAs-of date: {settings.today}\n"
            f"Error: {type(exc).__name__}: {exc}\n"
            "The dashboard still shows the last successful load. Details: ops.pipeline_run, "
            "ops.dq_result and the run log.",
        )
        raise
    finally:
        engine.dispose()
    for warning in result.warnings:
        log_event("dq warning", check=warning.check.name, observed=warning.observed)
    return result


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level)
    try:
        if args.command == "init-db":
            engine = make_engine(settings.database_url)
            try:
                log_event("database initialised", files=apply_ddl(engine, settings.ddl_dir))
            finally:
                engine.dispose()
        elif args.command == "run":
            execute_run(settings, args.trigger)
    except Exception as exc:
        log_event(
            "command failed",
            level=logging.ERROR,
            command=args.command,
            error=f"{type(exc).__name__}: {exc}",
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
