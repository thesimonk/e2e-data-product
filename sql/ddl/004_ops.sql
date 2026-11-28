-- Operational tables: pipeline run log, data-quality results and rejected (quarantined) rows.
-- The dashboard reads ops.pipeline_run to show the last refresh time and run status.

-- ---------------------------------------------------------------- pipeline_run

CREATE TABLE IF NOT EXISTS ops.pipeline_run (
    run_id         uuid        NOT NULL,
    trigger        text        NOT NULL,  -- schedule, manual or backfill
    as_of_date     date        NOT NULL,  -- business "today" used for future-date and freshness checks
    status         text        NOT NULL,
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    step_counts    jsonb       NOT NULL DEFAULT '{}'::jsonb,  -- rows in, out and rejected per step
    error_message  text,
    CONSTRAINT pk_pipeline_run PRIMARY KEY (run_id),
    CONSTRAINT ck_pipeline_run_trigger CHECK (trigger IN ('schedule', 'manual', 'backfill')),
    CONSTRAINT ck_pipeline_run_status CHECK (status IN ('running', 'success', 'failed')),
    CONSTRAINT ck_pipeline_run_finished CHECK ((status = 'running') = (finished_at IS NULL)),
    CONSTRAINT ck_pipeline_run_order CHECK (finished_at IS NULL OR finished_at >= started_at),
    CONSTRAINT ck_pipeline_run_error CHECK (status <> 'failed' OR error_message IS NOT NULL)
);
COMMENT ON TABLE ops.pipeline_run IS 'One row per pipeline run, with status and row counts per step';

CREATE INDEX IF NOT EXISTS ix_pipeline_run_started_at ON ops.pipeline_run (started_at DESC);

-- ---------------------------------------------------------------- dq_result

CREATE TABLE IF NOT EXISTS ops.dq_result (
    dq_result_id  bigint      GENERATED ALWAYS AS IDENTITY,
    run_id        uuid        NOT NULL,
    check_name    text        NOT NULL,  -- e.g. not_null.fct_payment.person_key
    check_type    text        NOT NULL,
    table_name    text        NOT NULL,
    severity      text        NOT NULL,  -- critical fails the run; warning is reported only
    passed        boolean     NOT NULL,
    observed      numeric,               -- e.g. number of failing rows
    details       text,
    checked_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_dq_result PRIMARY KEY (dq_result_id),
    CONSTRAINT uq_dq_result_run_check UNIQUE (run_id, check_name),
    CONSTRAINT fk_dq_result_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id),
    CONSTRAINT ck_dq_result_check_type CHECK (
        check_type IN ('not_null', 'unique', 'relationship', 'accepted_values', 'row_count', 'freshness', 'custom')
    ),
    CONSTRAINT ck_dq_result_severity CHECK (severity IN ('critical', 'warning'))
);
COMMENT ON TABLE ops.dq_result IS 'One row per data-quality check per pipeline run';

-- ---------------------------------------------------------------- rejects

CREATE TABLE IF NOT EXISTS ops.rejects (
    reject_id          bigint      GENERATED ALWAYS AS IDENTITY,
    source_name        text        NOT NULL,  -- source extract name, e.g. leads
    record_hash        text        NOT NULL,  -- sha256 of the raw row; same row, same hash across runs
    reason_code        text        NOT NULL,  -- e.g. FUTURE_DATE, DUPLICATE_TXN, UNKNOWN_STUDENT
    reason_detail      text,
    source_file        text        NOT NULL,
    source_row_number  integer     NOT NULL,  -- 1-based data row in the file, header excluded
    raw_record         jsonb       NOT NULL,  -- the row exactly as delivered
    first_run_id       uuid        NOT NULL,
    last_run_id        uuid        NOT NULL,
    first_seen_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_rejects PRIMARY KEY (reject_id),
    CONSTRAINT uq_rejects_record UNIQUE (source_name, record_hash, reason_code),
    CONSTRAINT fk_rejects_first_run_id FOREIGN KEY (first_run_id) REFERENCES ops.pipeline_run (run_id),
    CONSTRAINT fk_rejects_last_run_id FOREIGN KEY (last_run_id) REFERENCES ops.pipeline_run (run_id),
    CONSTRAINT ck_rejects_source_name CHECK (
        source_name IN ('leads', 'applications', 'payments', 'campaigns', 'program_fees', 'intakes')
    ),
    CONSTRAINT ck_rejects_reason_code CHECK (reason_code ~ '^[A-Z][A-Z_]*$'),
    CONSTRAINT ck_rejects_row_number CHECK (source_row_number >= 1)
);
COMMENT ON TABLE ops.rejects IS
    'Quarantine: one row per source row and reason it was rejected. Re-runs update last_run_id instead of adding duplicates.';

CREATE INDEX IF NOT EXISTS ix_rejects_reason ON ops.rejects (source_name, reason_code);
CREATE INDEX IF NOT EXISTS ix_rejects_first_run_id ON ops.rejects (first_run_id);
CREATE INDEX IF NOT EXISTS ix_rejects_last_run_id ON ops.rejects (last_run_id);
