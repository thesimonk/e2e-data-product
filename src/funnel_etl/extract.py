"""Extract: land source CSV files in the raw schema exactly as delivered.

No cleaning happens here. Every value stays text, and each row gets its file hash,
row number and a hash of its content so it can be traced and de-duplicated later.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import Connection, MetaData, Table, text
from sqlalchemy.dialects.postgresql import insert

from funnel_etl.config import SourceConfig
from funnel_etl.log import log_step


class SourceSchemaError(ValueError):
    """The file header does not match the configured columns."""


@dataclass(frozen=True)
class ExtractResult:
    source: str
    file_sha256: str
    rows_read: int
    rows_inserted: int


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def record_hash(values: list[str]) -> str:
    """Stable hash of one row's values. The unit separator avoids 'a,b'+'c' == 'a'+'b,c' clashes."""
    return hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()


def read_source(path: Path, columns: list[str]) -> pd.DataFrame:
    """Read a CSV as text. Blanks stay empty strings; nothing is converted or dropped."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if list(df.columns) != columns:
        raise SourceSchemaError(f"{path.name}: expected columns {columns}, got {list(df.columns)}")
    df["source_row_number"] = range(1, len(df) + 1)
    df["record_hash"] = [record_hash(list(row)) for row in df[columns].itertuples(index=False)]
    return df


def extract_source(
    conn: Connection, name: str, source: SourceConfig, data_dir: Path, run_id: str
) -> ExtractResult:
    """Load one source file into raw.<name>. Rows already landed from the same file are skipped."""
    path = data_dir / source.file
    sha = file_sha256(path)
    df = read_source(path, source.columns)
    df["run_id"] = run_id
    df["source_file"] = source.file
    df["file_sha256"] = sha

    table = Table(name, MetaData(schema="raw"), autoload_with=conn)
    count_sql = text(f"SELECT count(*) FROM raw.{name} WHERE file_sha256 = :sha")
    before = conn.execute(count_sql, {"sha": sha}).scalar_one()
    if len(df):
        stmt = insert(table).on_conflict_do_nothing(
            index_elements=["file_sha256", "source_row_number"]
        )
        conn.execute(stmt, df.to_dict("records"))
    inserted = conn.execute(count_sql, {"sha": sha}).scalar_one() - before

    conn.execute(
        text(
            "INSERT INTO ops.source_file "
            "(source_name, file_sha256, file_name, row_count, first_run_id) "
            "VALUES (:name, :sha, :file, :rows, :run_id) ON CONFLICT DO NOTHING"
        ),
        {"name": name, "sha": sha, "file": source.file, "rows": len(df), "run_id": run_id},
    )
    log_step("extract", name, rows_in=len(df), rows_out=inserted)
    return ExtractResult(name, sha, len(df), inserted)
