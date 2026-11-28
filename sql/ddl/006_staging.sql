-- Staging layer: typed, cleaned rows ready to load into the star schema.
-- Rebuilt from raw on every run (truncate + insert), so it always reflects the latest delivery.
-- Every table keeps source_file, source_row_number and record_hash to trace rows back to raw.

CREATE TABLE IF NOT EXISTS staging.intakes (
    intake_code        text    NOT NULL,
    start_date         date    NOT NULL,
    next_start_date    date,
    source_file        text    NOT NULL,
    source_row_number  integer NOT NULL,
    record_hash        text    NOT NULL,
    CONSTRAINT pk_staging_intakes PRIMARY KEY (intake_code)
);

CREATE TABLE IF NOT EXISTS staging.program_fees (
    program_lineage    text          NOT NULL,
    program_name       text          NOT NULL,
    effective_from     date          NOT NULL,
    fee_kes            numeric(14,2) NOT NULL,
    source_file        text          NOT NULL,
    source_row_number  integer       NOT NULL,
    record_hash        text          NOT NULL,
    CONSTRAINT pk_staging_program_fees PRIMARY KEY (program_name, effective_from)
);

CREATE TABLE IF NOT EXISTS staging.leads (
    lead_id            text      NOT NULL,
    email              text,
    phone              text,
    full_name          text,
    program_lineage    text      NOT NULL,
    campaign_name      text      NOT NULL,  -- Unattributed when blank or not matched
    campaign_matched   boolean   NOT NULL,  -- false when campaign text was present but not recognised
    channel_name       text      NOT NULL,
    created_date       date      NOT NULL,
    updated_at         timestamp NOT NULL,
    intake_code        text,                -- first intake starting at least N days after created_date
    source_file        text      NOT NULL,
    source_row_number  integer   NOT NULL,
    record_hash        text      NOT NULL,
    CONSTRAINT pk_staging_leads PRIMARY KEY (lead_id),
    CONSTRAINT ck_staging_leads_contact CHECK (email IS NOT NULL OR phone IS NOT NULL)
);

COMMENT ON TABLE staging.intakes IS 'Cleaned intakes.csv, one row per intake';
COMMENT ON TABLE staging.program_fees IS 'Cleaned program_fees.csv, one row per program name and effective date';
COMMENT ON TABLE staging.leads IS 'Cleaned leads.csv, one row per lead_id';
