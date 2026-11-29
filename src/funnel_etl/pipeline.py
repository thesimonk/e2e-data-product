"""Pipeline orchestration: run every step for one run, all-or-nothing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import Connection, Engine

from funnel_etl.config import PipelineConfig
from funnel_etl.extract import extract_source
from funnel_etl.identity import person_token, resolve_identities
from funnel_etl.load import load_warehouse, refresh_marts
from funnel_etl.log import log_event, log_step
from funnel_etl.mapping import NameMapper
from funnel_etl.quality import (
    CRITICAL,
    WARNING,
    CheckResult,
    DataQualityError,
    build_checks,
    failed,
    record_results,
    reject_share_checks,
    run_checks,
)
from funnel_etl.rejects import write_rejects
from funnel_etl.runs import finish_run, start_run
from funnel_etl.transform import (
    TransformResult,
    read_current,
    transform_applications,
    transform_campaigns,
    transform_intakes,
    transform_leads,
    transform_payments,
    transform_program_fees,
    write_staging,
)

# Used by tests and local experiments only; the CLI and scheduler always pass PSEUDONYM_KEY.
DEV_PSEUDONYM_KEY = "development-only-key"


@dataclass
class RunResult:
    run_id: str
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def warnings(self) -> list[CheckResult]:
        return failed(self.checks, WARNING)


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
    as_of: date,
    run_id: str,
    counts: dict,
    pseudonym_key: str,
) -> None:
    mapper = NameMapper(config)

    def raw(name: str):
        source = config.sources[name]
        return read_current(conn, name, source.columns, source.key_columns), source.columns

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
    people["person_token"] = [person_token(k, pseudonym_key) for k in people["identity_key"]]
    write_staging(conn, "people", people)
    log_step("identity", "people", rows_in=len(leads.clean) + len(apps.clean), rows_out=len(people))
    counts["people"] = {"rows_out": len(people)}

    pay_raw, cols = raw("payments")
    payments = transform_payments(pay_raw, cols, config, apps.clean, as_of)
    _stage(conn, "payments", payments, run_id, len(pay_raw), counts)

    camp_raw, cols = raw("campaigns")
    campaigns = transform_campaigns(camp_raw, cols, config, mapper, as_of)
    _stage(conn, "campaigns", campaigns, run_id, len(camp_raw), counts)


def _quality(
    conn: Connection, config: PipelineConfig, as_of: date, step_counts: dict
) -> list[CheckResult]:
    results = run_checks(conn, build_checks(config, as_of))
    results += reject_share_checks(step_counts, config.thresholds.max_reject_share)
    for r in results:
        if not r.passed:
            log_event(
                f"dq {r.check.severity} failed: {r.check.name}",
                check=r.check.name,
                severity=r.check.severity,
                observed=r.observed,
                max_allowed=r.check.max_allowed,
            )
    if failed(results, CRITICAL):
        raise DataQualityError(results)
    return results


def run_pipeline(
    engine: Engine,
    config: PipelineConfig,
    data_dir: Path,
    as_of: date,
    trigger: str = "manual",
    pseudonym_key: str = DEV_PSEUDONYM_KEY,
) -> RunResult:
    """Run the pipeline once.

    All steps share one transaction: if any step or any critical data-quality check fails,
    nothing from this run is kept, the run is marked failed with the error, and the error is
    raised again. Check results are recorded either way.
    """
    run_id = start_run(engine, trigger, as_of)
    step_counts: dict = {"extract": {}, "transform": {}, "load": {}}
    try:
        with engine.begin() as conn:
            for name, source in config.sources.items():
                result = extract_source(conn, name, source, data_dir, run_id)
                step_counts["extract"][name] = {
                    "rows_in": result.rows_read,
                    "rows_out": result.rows_inserted,
                }
            _transform(conn, config, as_of, run_id, step_counts["transform"], pseudonym_key)
            step_counts["load"] = load_warehouse(conn, config, NameMapper(config))
            checks = _quality(conn, config, as_of, step_counts)
            refresh_marts(conn)  # only after the checks pass
    except DataQualityError as exc:
        record_results(engine, run_id, exc.results)
        finish_run(engine, run_id, step_counts, error=exc)
        raise
    except Exception as exc:
        finish_run(engine, run_id, step_counts, error=exc)
        raise
    record_results(engine, run_id, checks)
    finish_run(engine, run_id, step_counts)
    return RunResult(run_id, checks)
