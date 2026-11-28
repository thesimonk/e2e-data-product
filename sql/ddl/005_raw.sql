-- Raw layer: every source extract exactly as delivered, all columns as text.
-- Append-only. The primary key (file_sha256, source_row_number) means loading the same
-- file twice adds nothing, so the raw layer is idempotent as well as replayable.

-- ---------------------------------------------------------------- file register

CREATE TABLE IF NOT EXISTS ops.source_file (
    source_name   text        NOT NULL,
    file_sha256   text        NOT NULL,
    file_name     text        NOT NULL,
    row_count     integer     NOT NULL,
    first_run_id  uuid        NOT NULL,
    loaded_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_source_file PRIMARY KEY (source_name, file_sha256),
    CONSTRAINT fk_source_file_first_run_id FOREIGN KEY (first_run_id) REFERENCES ops.pipeline_run (run_id),
    CONSTRAINT ck_source_file_row_count CHECK (row_count >= 0)
);
COMMENT ON TABLE ops.source_file IS 'One row per distinct source file content loaded into raw, keyed by its sha256';

CREATE INDEX IF NOT EXISTS ix_source_file_first_run_id ON ops.source_file (first_run_id);

-- ---------------------------------------------------------------- raw tables
-- Every raw table ends with the same load metadata columns.

CREATE TABLE IF NOT EXISTS raw.leads (
    lead_id text, email text, phone text, full_name text, program_interest text,
    campaign text, source text, created_date text, updated_at text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_leads PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_leads_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

CREATE TABLE IF NOT EXISTS raw.applications (
    application_id text, lead_id text, email text, program text, intake text,
    status text, applied_date text, decision_date text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_applications PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_applications_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

CREATE TABLE IF NOT EXISTS raw.payments (
    transaction_id text, student_email text, application_id text, amount text,
    currency text, payment_date text, type text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_payments PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_payments_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

CREATE TABLE IF NOT EXISTS raw.campaigns (
    campaign text, channel text, month text, spend text, currency text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_campaigns PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_campaigns_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

CREATE TABLE IF NOT EXISTS raw.program_fees (
    program text, effective_from text, fee_kes text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_program_fees PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_program_fees_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

CREATE TABLE IF NOT EXISTS raw.intakes (
    intake text, start_date text,
    run_id uuid NOT NULL, source_file text NOT NULL, file_sha256 text NOT NULL,
    source_row_number integer NOT NULL, record_hash text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_raw_intakes PRIMARY KEY (file_sha256, source_row_number),
    CONSTRAINT fk_raw_intakes_run_id FOREIGN KEY (run_id) REFERENCES ops.pipeline_run (run_id)
);

COMMENT ON TABLE raw.leads IS 'Grain: one row per row of a delivered leads.csv file, as text';
COMMENT ON TABLE raw.applications IS 'Grain: one row per row of a delivered applications.csv file, as text';
COMMENT ON TABLE raw.payments IS 'Grain: one row per row of a delivered payments.csv file, as text';
COMMENT ON TABLE raw.campaigns IS 'Grain: one row per row of a delivered campaigns.csv file, as text';
COMMENT ON TABLE raw.program_fees IS 'Grain: one row per row of a delivered program_fees.csv file, as text';
COMMENT ON TABLE raw.intakes IS 'Grain: one row per row of a delivered intakes.csv file, as text';

CREATE INDEX IF NOT EXISTS ix_raw_leads_run_id ON raw.leads (run_id);
CREATE INDEX IF NOT EXISTS ix_raw_applications_run_id ON raw.applications (run_id);
CREATE INDEX IF NOT EXISTS ix_raw_payments_run_id ON raw.payments (run_id);
CREATE INDEX IF NOT EXISTS ix_raw_campaigns_run_id ON raw.campaigns (run_id);
CREATE INDEX IF NOT EXISTS ix_raw_program_fees_run_id ON raw.program_fees (run_id);
CREATE INDEX IF NOT EXISTS ix_raw_intakes_run_id ON raw.intakes (run_id);
