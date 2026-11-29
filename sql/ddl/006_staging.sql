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
    identity_key       text      NOT NULL,  -- person this lead belongs to (see identity.py)
    source_file        text      NOT NULL,
    source_row_number  integer   NOT NULL,
    record_hash        text      NOT NULL,
    CONSTRAINT pk_staging_leads PRIMARY KEY (lead_id),
    CONSTRAINT ck_staging_leads_contact CHECK (email IS NOT NULL OR phone IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS staging.applications (
    application_id       text    NOT NULL,
    lead_id              text,              -- as given; may be blank or not found in leads
    lead_matched         boolean NOT NULL,  -- lead_id found in staging.leads
    email                text,
    program_lineage      text    NOT NULL,
    intake_code          text    NOT NULL,
    status               text    NOT NULL,
    applied_date         date,              -- blanked when it could not be right (see issue)
    applied_date_issue   text,              -- FUTURE when the source date was after the as-of date
    decision_date        date,              -- blanked when it could not be right (see issue)
    decision_date_issue  text,              -- BEFORE_APPLIED or FUTURE when the source date was blanked
    identity_key         text    NOT NULL,
    source_file          text    NOT NULL,
    source_row_number    integer NOT NULL,
    record_hash          text    NOT NULL,
    CONSTRAINT pk_staging_applications PRIMARY KEY (application_id)
);

CREATE TABLE IF NOT EXISTS staging.people (
    identity_key  text NOT NULL,  -- 'email:<email>' or 'phone:<phone>'
    email         text,
    phone         text,
    full_name     text,
    person_token  text NOT NULL,  -- keyed pseudonym (HMAC-SHA256), see identity.py
    CONSTRAINT pk_staging_people PRIMARY KEY (identity_key)
);

CREATE TABLE IF NOT EXISTS staging.payments (
    transaction_id     text          NOT NULL,
    application_id     text          NOT NULL,  -- from the source, or found by student email
    student_email      text,
    amount_original    numeric(14,2) NOT NULL,  -- refunds negative
    currency           char(3)       NOT NULL,
    fx_rate            numeric(12,4) NOT NULL,
    amount_kes         numeric(14,2) NOT NULL,
    payment_date       date          NOT NULL,
    is_refund          boolean       NOT NULL,
    identity_key       text          NOT NULL,  -- person of the linked application
    source_file        text          NOT NULL,
    source_row_number  integer       NOT NULL,
    record_hash        text          NOT NULL,
    CONSTRAINT pk_staging_payments PRIMARY KEY (transaction_id)
);

CREATE TABLE IF NOT EXISTS staging.campaigns (
    campaign_name      text          NOT NULL,
    channel_name       text          NOT NULL,
    month_start        date          NOT NULL,
    spend_original     numeric(14,2) NOT NULL,
    currency           char(3)       NOT NULL,  -- from the column, or from the spend text when blank
    fx_rate            numeric(12,4) NOT NULL,
    spend_kes          numeric(14,2) NOT NULL,
    source_file        text          NOT NULL,
    source_row_number  integer       NOT NULL,
    record_hash        text          NOT NULL,
    CONSTRAINT pk_staging_campaigns PRIMARY KEY (campaign_name, month_start)
);

COMMENT ON TABLE staging.payments IS 'Cleaned payments.csv, one row per unique transaction_id';
COMMENT ON TABLE staging.campaigns IS 'Cleaned campaigns.csv, one row per campaign per month';
COMMENT ON TABLE staging.applications IS 'Cleaned applications.csv, one row per application_id';
COMMENT ON TABLE staging.people IS 'One row per resolved person across leads and applications';
COMMENT ON TABLE staging.intakes IS 'Cleaned intakes.csv, one row per intake';
COMMENT ON TABLE staging.program_fees IS 'Cleaned program_fees.csv, one row per program name and effective date';
COMMENT ON TABLE staging.leads IS 'Cleaned leads.csv, one row per lead_id';
