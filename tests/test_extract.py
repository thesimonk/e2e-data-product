from pathlib import Path

import pytest
from sqlalchemy import text

from funnel_etl.config import SourceConfig
from funnel_etl.extract import SourceSchemaError, extract_source, read_source, record_hash

INTAKES = SourceConfig(file="intakes.csv", key="intake", columns=["intake", "start_date"])


def write_intakes(folder: Path, body: str, newline: str = "\n") -> None:
    (folder / "intakes.csv").write_bytes(body.replace("\n", newline).encode("utf-8"))


# ---------------------------------------------------------------- unit


def test_read_source_keeps_text_blanks_and_numbers_rows(tmp_path):
    write_intakes(tmp_path, "intake,start_date\n2026-01,\n007,2026-03-09\n", newline="\r\n")

    df = read_source(tmp_path / "intakes.csv", INTAKES.columns)

    assert df["intake"].tolist() == ["2026-01", "007"]  # leading zeros kept, CRLF handled
    assert df["start_date"].tolist() == ["", "2026-03-09"]  # blank stays blank, not NaN
    assert df["source_row_number"].tolist() == [1, 2]


def test_read_source_rejects_unexpected_header(tmp_path):
    write_intakes(tmp_path, "intake,start\n2026-01,2026-01-12\n")

    with pytest.raises(SourceSchemaError, match="expected columns"):
        read_source(tmp_path / "intakes.csv", INTAKES.columns)


def test_record_hash_separates_fields():
    assert record_hash(["a,b", "c"]) != record_hash(["a", "b,c"])
    assert record_hash(["x", "y"]) == record_hash(["x", "y"])


# ---------------------------------------------------------------- integration


def raw_intake_rows(engine, sha):
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT intake, source_row_number FROM raw.intakes "
                "WHERE file_sha256 = :s ORDER BY 2"
            ),
            {"s": sha},
        ).all()


@pytest.mark.integration
def test_extract_lands_rows_once(engine, run_id, tmp_path):
    write_intakes(tmp_path, "intake,start_date\n2026-01,2026-01-12\n2026-03,2026-03-09\n")

    with engine.begin() as conn:
        first = extract_source(conn, "intakes", INTAKES, tmp_path, run_id)
    with engine.begin() as conn:
        second = extract_source(conn, "intakes", INTAKES, tmp_path, run_id)

    assert (first.rows_read, first.rows_inserted) == (2, 2)
    assert (second.rows_read, second.rows_inserted) == (2, 0)  # same file again adds nothing
    assert raw_intake_rows(engine, first.file_sha256) == [("2026-01", 1), ("2026-03", 2)]
    with engine.connect() as conn:
        registered = conn.execute(
            text("SELECT row_count FROM ops.source_file WHERE file_sha256 = :s"),
            {"s": first.file_sha256},
        ).scalar_one()
    assert registered == 2


@pytest.mark.integration
def test_extract_changed_file_is_landed_as_new_file(engine, run_id, tmp_path):
    write_intakes(tmp_path, "intake,start_date\n2026-05,2026-05-11\n")
    with engine.begin() as conn:
        old = extract_source(conn, "intakes", INTAKES, tmp_path, run_id)

    write_intakes(tmp_path, "intake,start_date\n2026-05,2026-05-11\n2026-07,2026-07-13\n")
    with engine.begin() as conn:
        new = extract_source(conn, "intakes", INTAKES, tmp_path, run_id)

    assert old.file_sha256 != new.file_sha256
    assert new.rows_inserted == 2
    assert len(raw_intake_rows(engine, old.file_sha256)) == 1  # earlier delivery kept untouched
