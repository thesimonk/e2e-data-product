"""Pipeline orchestration: run every step for one run, all-or-nothing."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import Connection, Engine

from funnel_etl.config import PipelineConfig
from funnel_etl.extract import ExtractResult, extract_source
from funnel_etl.identity import resolve_identities
from funnel_etl.load import load_warehouse
from funnel_etl.log import log_step
from funnel_etl.mapping import NameMapper
from funnel_etl.rejects import write_rejects
from funnel_etl.runs import finish_run, start_run
from funnel_etl.transform import (
    TransformResult,
    read_raw,
    transform_applications,
    transform_campaigns,
    transform_intakes,
    transform_leads,
    transform_payments,
    transform_program_fees,
    write_staging,
)


def _stage(
    conn: Connection, name: str, result: TransformResult, run_id: str, rows_in: int, counts: dict
) -> None:
    """Write one source's clean rows to staging and its rejects to ops.rejects."""
    staged = write_staging(conn, name, result.clean)
    rejected = write_rejects(conn, name, result.rejects, run_id)
    log_step("transform", name, rows_in=rows_in, rows_out=staged, rows_rejected=rejected)
    counts[name] = {"rows_in": rows_in, "rows_out": staged, "rows_rejected": rejected}


def _transform(
    conn: Connection,
    config: PipelineConfig,
    extracted: dict[str, ExtractResult],
    as_of: date,
    run_id: str,
    counts: dict,
) -> None:
    mapper = NameMapper(config)

    def raw(name: str):
        source = config.sources[name]
        return read_raw(conn, name, extracted[name].file_sha256, source.columns), source.columns

    intakes_raw, cols = raw("intakes")
    intakes = transform_intakes(intakes_raw, cols)
    _stage(conn, "intakes", intakes, run_id, len(intakes_raw), counts)

    fees_raw, cols = raw("program_fees")
    _stage(
        conn,
        "program_fees",
        transform_program_fees(fees_raw, cols, mapper),
        run_id,
        len(fees_raw),
        counts,
    )

    leads_raw, cols = raw("leads")
    leads = transform_leads(
        leads_raw, cols, mapper, intakes.clean, as_of, config.thresholds.intake_lead_days
    )

    apps_raw, cols = raw("applications")
    apps = transform_applications(
        apps_raw,
        cols,
        mapper,
        intake_codes=set(intakes.clean["intake_code"]),
        lead_ids=set(leads.clean["lead_id"]),
        as_of=as_of,
    )

    leads.clean, apps.clean, people = resolve_identities(leads.clean, apps.clean)
    _stage(conn, "leads", leads, run_id, len(leads_raw), counts)
    _stage(conn, "applications", apps, run_id, len(apps_raw), counts)
    write_staging(conn, "people", people)
    log_step("identity", "people", rows_in=len(leads.clean) + len(apps.clean), rows_out=len(people))
    counts["people"] = {"rows_out": len(people)}

    pay_raw, cols = raw("payments")
    payments = transform_payments(pay_raw, cols, config, apps.clean, as_of)
    _stage(conn, "payments", payments, run_id, len(pay_raw), counts)

    camp_raw, cols = raw("campaigns")
    campaigns = transform_campaigns(camp_raw, cols, config, mapper, as_of)
    _stage(conn, "campaigns", campaigns, run_id, len(camp_raw), counts)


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
    step_counts: dict = {"extract": {}, "transform": {}, "load": {}}
    try:
        with engine.begin() as conn:
            extracted = {}
            for name, source in config.sources.items():
                result = extract_source(conn, name, source, data_dir, run_id)
                extracted[name] = result
                step_counts["extract"][name] = {
                    "rows_in": result.rows_read,
                    "rows_out": result.rows_inserted,
                }
            _transform(conn, config, extracted, as_of, run_id, step_counts["transform"])
            step_counts["load"] = load_warehouse(conn, config, NameMapper(config))
    except Exception as exc:
        finish_run(engine, run_id, step_counts, error=exc)
        raise
    finish_run(engine, run_id, step_counts)
    return run_id
