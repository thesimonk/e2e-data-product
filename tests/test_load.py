from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from funnel_etl.config import load_config
from funnel_etl.load import ProgramVersion, program_versions
from funnel_etl.pipeline import run_pipeline


def fees(rows):
    return pd.DataFrame(rows, columns=["program_lineage", "program_name", "effective_from"])


def test_rename_starts_a_new_version_and_closes_the_old_one():
    versions = program_versions(
        fees(
            [
                ["software-engineering", "Full-Stack Software Engineering", date(2026, 3, 1)],
                ["software-engineering", "Software Engineering", date(2025, 1, 1)],
            ]
        )
    )

    assert versions == [
        ProgramVersion(
            "software-engineering", "Software Engineering", date(2025, 1, 1), date(2026, 3, 1)
        ),
        ProgramVersion(
            "software-engineering", "Full-Stack Software Engineering", date(2026, 3, 1), None
        ),
    ]
    assert [v.is_current for v in versions] == [False, True]


def test_fee_change_without_rename_keeps_one_version():
    versions = program_versions(
        fees(
            [
                ["data-science", "Data Science", date(2025, 1, 1)],
                ["data-science", "Data Science", date(2026, 6, 1)],  # price rise only
            ]
        )
    )

    assert versions == [ProgramVersion("data-science", "Data Science", date(2025, 1, 1), None)]


def test_each_lineage_has_exactly_one_current_version():
    versions = program_versions(
        fees(
            [
                ["a", "A", date(2025, 1, 1)],
                ["a", "A2", date(2025, 6, 1)],
                ["a", "A3", date(2026, 1, 1)],
                ["b", "B", date(2025, 1, 1)],
            ]
        )
    )

    current = [v.lineage for v in versions if v.is_current]
    assert sorted(current) == ["a", "b"]
    a = [v for v in versions if v.lineage == "a"]
    assert [(v.valid_from, v.valid_to) for v in a] == [
        (date(2025, 1, 1), date(2025, 6, 1)),
        (date(2025, 6, 1), date(2026, 1, 1)),
        (date(2026, 1, 1), None),
    ]


# ---------------------------------------------------------------- integration: real data

REPO = Path(__file__).resolve().parents[1]
CONFIG = load_config(REPO / "config" / "pipeline.yaml")
AS_OF = date(2026, 11, 20)

TABLES = [
    "dw.dim_person",
    "dw.dim_program",
    "dw.fct_lead",
    "dw.fct_application",
    "dw.fct_payment",
    "dw.fct_campaign_spend",
    "ops.rejects",
]


def table_counts(engine):
    with engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES}


def last_load_counts(engine):
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT step_counts->'load' FROM ops.pipeline_run ORDER BY started_at DESC LIMIT 1"
            )
        ).scalar_one()


@pytest.mark.integration
def test_real_data_loads_fully_and_a_rerun_changes_nothing(clean_engine):
    data_dir = REPO / "data" / "raw"

    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)
    first = table_counts(clean_engine)
    run_pipeline(clean_engine, CONFIG, data_dir, AS_OF)
    second = table_counts(clean_engine)

    assert first == second
    assert first["dw.fct_lead"] == 20000
    assert first["dw.fct_application"] == 6000
    assert first["dw.fct_payment"] == 8990 - 284 - 180  # minus duplicate rows, unknown students
    assert first["dw.fct_campaign_spend"] == 285
    assert first["dw.dim_program"] == 5  # 4 programs, one renamed
    assert first["ops.rejects"] == 284 + 180

    changed = last_load_counts(clean_engine)
    facts = ["fct_lead", "fct_application", "fct_payment", "fct_campaign_spend", "dim_person"]
    assert {t: changed[t] for t in facts} == dict.fromkeys(facts, 0)

    with clean_engine.connect() as conn:
        old_name = conn.execute(
            text(
                "SELECT count(*) FROM dw.fct_application a "
                "JOIN dw.dim_program p USING (program_key) "
                "WHERE p.program_name = 'Software Engineering'"
            )
        ).scalar_one()
    assert old_name == 421  # applications made before the 2026-03-01 rename keep the old name
