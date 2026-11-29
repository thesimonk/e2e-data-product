"""Performance testing on a scaled-up copy of the warehouse.

    python scripts/perf.py generate --copies 49     # 1,000,000 leads
    python scripts/perf.py benchmark                # time every query in sql/queries
    python scripts/perf.py explain q2_cost_per_lead_and_enrolled.sql --out docs/perf/x.txt
    python scripts/perf.py dashboard                # render time of every dashboard view

Connection settings come from the environment (.env), like the pipeline. To protect real data,
the database name must end in "perf". Run one normal pipeline run in it first.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

from sqlalchemy import create_engine, text

from funnel_etl.load import MARTS
from funnel_etl.settings import Settings

REPO = Path(__file__).resolve().parents[1]
QUERIES = REPO / "sql" / "queries"


def engine_for_perf():
    settings = Settings()
    if not settings.postgres_db.endswith("perf"):
        sys.exit(f"refusing to run against {settings.postgres_db!r}: name must end in 'perf'")
    return create_engine(settings.database_url, isolation_level="AUTOCOMMIT")


def generate(copies: int) -> None:
    sql = (
        (REPO / "sql" / "perf" / "generate_volume.sql").read_text().replace("{copies}", str(copies))
    )
    engine = engine_for_perf()
    with engine.connect() as conn:
        driver = conn.connection.driver_connection
        started = time.perf_counter()
        with driver.transaction():
            driver.execute(sql)
        print(f"generated in {time.perf_counter() - started:.0f}s")
        for table in ("dim_person", "fct_lead", "fct_application", "fct_payment"):
            driver.execute(f"VACUUM ANALYZE dw.{table}")
        for view in MARTS:
            driver.execute(f"REFRESH MATERIALIZED VIEW {view}")
        for table in ("fct_lead", "fct_application", "fct_payment", "dim_person"):
            rows = conn.execute(text(f"SELECT count(*) FROM dw.{table}")).scalar_one()
            print(f"{table:16} {rows:>10,}")


def benchmark(runs: int) -> None:
    engine = engine_for_perf()
    print("| query | median ms | runs |\n| --- | ---: | ---: |")
    with engine.connect() as conn:
        driver = conn.connection.driver_connection
        for path in sorted(QUERIES.glob("*.sql")):
            sql = path.read_text()
            timings = []
            for _ in range(runs):
                started = time.perf_counter()
                driver.execute(sql).fetchall()
                timings.append((time.perf_counter() - started) * 1000)
            print(f"| {path.name} | {statistics.median(timings):,.0f} | {runs} |")


def explain(query: str, out: Path | None) -> None:
    engine = engine_for_perf()
    sql = "\n".join(
        line for line in (QUERIES / query).read_text().splitlines() if not line.startswith("--")
    )
    with engine.connect() as conn:
        rows = conn.connection.driver_connection.execute(
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + sql
        ).fetchall()
    plan = "\n".join(r[0] for r in rows) + "\n"
    if out:
        out.write_text(plan)
    print(plan)


DASHBOARD_FILTERS = {
    "no filters": {},
    "one intake + program": {"filter-intake": ["2026-05"], "filter-program": ["data-science"]},
    "date range": {"start": "2026-03-01", "end": "2026-06-30"},
}


def dashboard() -> None:
    """Render every view through the real app with an empty cache and time it."""
    from pydantic import SecretStr

    from funnel_app.app import create_app

    engine_for_perf().dispose()  # only checks the database name
    settings = Settings(
        flask_secret_key=SecretStr("perf"),
        app_users=SecretStr("perf:admin:perf"),
        cache_timeout_seconds=1,
    )
    print("| view | filters | first render ms |\n| --- | --- | ---: |")
    for label, chosen in DASHBOARD_FILTERS.items():
        # new app = empty cache; it builds its own engine exactly as in production
        client = create_app(settings).test_client()
        client.post("/login", data={"username": "perf", "password": "perf"})
        for tab in ("funnel", "marketing", "revenue", "timing", "quality"):
            payload = {
                "output": "view.children",
                "outputs": {"id": "view", "property": "children"},
                "inputs": [
                    {"id": "tabs", "property": "value", "value": tab},
                    {
                        "id": "filter-intake",
                        "property": "value",
                        "value": chosen.get("filter-intake"),
                    },
                    {
                        "id": "filter-program",
                        "property": "value",
                        "value": chosen.get("filter-program"),
                    },
                    {"id": "filter-dates", "property": "start_date", "value": chosen.get("start")},
                    {"id": "filter-dates", "property": "end_date", "value": chosen.get("end")},
                ],
                "changedPropIds": ["tabs.value"],
            }
            started = time.perf_counter()
            response = client.post("/_dash-update-component", json=payload)
            elapsed = (time.perf_counter() - started) * 1000
            assert response.status_code == 200, response.data[:200]
            print(f"| {tab} | {label} | {elapsed:,.0f} |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate")
    gen.add_argument("--copies", type=int, default=49)
    bench = commands.add_parser("benchmark")
    bench.add_argument("--runs", type=int, default=3)
    exp = commands.add_parser("explain")
    exp.add_argument("query")
    exp.add_argument("--out", type=Path)
    commands.add_parser("dashboard")
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.copies)
    elif args.command == "benchmark":
        benchmark(args.runs)
    elif args.command == "dashboard":
        dashboard()
    else:
        explain(args.query, args.out)


if __name__ == "__main__":
    main()
