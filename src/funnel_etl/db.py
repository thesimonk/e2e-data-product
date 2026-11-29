"""Database helpers: engine creation and applying the DDL files."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine

DDL_DIR = Path(__file__).resolve().parents[2] / "sql" / "ddl"


def make_engine(database_url: str, work_mem: str | None = None) -> Engine:
    """Engine with connection checks. `work_mem` raises PostgreSQL's per-sort memory for this
    engine's connections only (the dashboard uses it so distinct counts hash in memory)."""
    connect_args = {"options": f"-c work_mem={work_mem}"} if work_mem else {}
    return create_engine(database_url, pool_pre_ping=True, connect_args=connect_args)


def apply_ddl(engine: Engine, ddl_dir: Path = DDL_DIR) -> list[str]:
    """Run every .sql file in name order. Files are idempotent, so this is safe to repeat."""
    applied = []
    with engine.begin() as conn:
        # Use the psycopg connection directly with no parameters, so '%' in SQL (modulo)
        # is not read as a placeholder.
        driver_conn = conn.connection.driver_connection
        for path in sorted(ddl_dir.glob("*.sql")):
            driver_conn.execute(path.read_text(encoding="utf-8"))
            applied.append(path.name)
    return applied
