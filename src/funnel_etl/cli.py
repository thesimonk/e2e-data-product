"""Command-line entry point: `funnel-etl init-db` and `funnel-etl run`."""

from __future__ import annotations

import argparse
import logging
import sys

from funnel_etl.config import load_config
from funnel_etl.db import apply_ddl, make_engine
from funnel_etl.log import configure_logging, log_event
from funnel_etl.pipeline import run_pipeline
from funnel_etl.runs import TRIGGERS
from funnel_etl.settings import Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="funnel-etl", description="Admissions funnel pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="create or update warehouse tables (safe to repeat)")
    run = commands.add_parser("run", help="run the pipeline once")
    run.add_argument("--trigger", choices=TRIGGERS, default="manual")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings.database_url)
    try:
        if args.command == "init-db":
            applied = apply_ddl(engine)
            log_event("database initialised", files=applied)
        elif args.command == "run":
            config = load_config(settings.pipeline_config)
            run_pipeline(engine, config, settings.data_dir, settings.today, args.trigger)
    except Exception as exc:
        # Logged here too: if the database is unreachable, no run row can record the error.
        log_event(
            "command failed",
            level=logging.ERROR,
            command=args.command,
            error=f"{type(exc).__name__}: {exc}",
        )
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
