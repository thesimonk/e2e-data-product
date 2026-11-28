"""Structured JSON logging with a run id on every line.

Each log line is one JSON object, so logs can be searched and counted by run, step and source.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

_run_id: ContextVar[str | None] = ContextVar("run_id", default=None)

logger = logging.getLogger("funnel_etl")


def set_run_id(run_id: str | None) -> None:
    _run_id.set(run_id)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "run_id": _run_id.get(),
            "msg": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.handlers[:] = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False


def log_event(msg: str, level: int = logging.INFO, **fields: object) -> None:
    logger.log(level, msg, extra={"fields": fields})


def log_step(step: str, source: str, rows_in: int, rows_out: int, rows_rejected: int = 0) -> None:
    """Record row counts for one pipeline step, e.g. transform of leads."""
    log_event(
        f"{step} {source}",
        step=step,
        source=source,
        rows_in=rows_in,
        rows_out=rows_out,
        rows_rejected=rows_rejected,
    )
