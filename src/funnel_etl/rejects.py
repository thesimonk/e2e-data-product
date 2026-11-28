"""Write quarantined rows to ops.rejects.

A row rejected again on a later run updates last_run_id instead of being inserted twice,
so re-running the pipeline never duplicates rejects.
"""

from __future__ import annotations

import json

import pandas as pd
from sqlalchemy import Connection, text

_UPSERT = text(
    """
    INSERT INTO ops.rejects (
        source_name, record_hash, reason_code, reason_detail, source_file, source_row_number,
        raw_record, first_run_id, last_run_id
    )
    VALUES (
        :source_name, :record_hash, :reason_code, :reason_detail, :source_file,
        :source_row_number, CAST(:raw_record AS jsonb), :run_id, :run_id
    )
    ON CONFLICT (source_name, record_hash, reason_code) DO UPDATE SET
        last_run_id = EXCLUDED.last_run_id,
        reason_detail = EXCLUDED.reason_detail,
        source_file = EXCLUDED.source_file,
        source_row_number = EXCLUDED.source_row_number
    """
)


def write_rejects(conn: Connection, source_name: str, rejects: pd.DataFrame, run_id: str) -> int:
    if rejects.empty:
        return 0
    params = [
        {
            "source_name": source_name,
            "record_hash": r["record_hash"],
            "reason_code": r["reason_code"],
            "reason_detail": r["reason_detail"],
            "source_file": r["source_file"],
            "source_row_number": int(r["source_row_number"]),
            "raw_record": json.dumps(r["raw_record"]),
            "run_id": run_id,
        }
        for r in rejects.to_dict("records")
    ]
    conn.execute(_UPSERT, params)
    return len(params)
