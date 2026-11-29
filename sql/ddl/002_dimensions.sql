-- Conformed dimensions and reference tables for the star schema.
-- Shared by every fact table so funnel, marketing and revenue numbers line up.

-- ---------------------------------------------------------------- dim_date

CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_key      integer     NOT NULL,  -- YYYYMMDD
    full_date     date        NOT NULL,
    year          smallint    NOT NULL,
    quarter       smallint    NOT NULL,
    month         smallint    NOT NULL,
    month_name    text        NOT NULL,
    month_start   date        NOT NULL,
    iso_week      smallint    NOT NULL,
    day_of_week   smallint    NOT NULL,  -- 1 = Monday, 7 = Sunday
    is_weekend    boolean     NOT NULL,
    CONSTRAINT pk_dim_date PRIMARY KEY (date_key),
    CONSTRAINT uq_dim_date_full_date UNIQUE (full_date),
    CONSTRAINT ck_dim_date_key CHECK (date_key = to_char(full_date, 'YYYYMMDD')::integer)
);
COMMENT ON TABLE dw.dim_date IS 'One row per calendar day, 2024-01-01 to 2027-12-31';

INSERT INTO dw.dim_date
SELECT to_char(d, 'YYYYMMDD')::integer,
       d::date,
       extract(year FROM d),
       extract(quarter FROM d),
       extract(month FROM d),
       to_char(d, 'FMMonth'),
       date_trunc('month', d)::date,
       extract(week FROM d),
       extract(isodow FROM d),
       extract(isodow FROM d) IN (6, 7)
FROM generate_series('2024-01-01'::date, '2027-12-31'::date, interval '1 day') AS d
ON CONFLICT (date_key) DO NOTHING;

CREATE INDEX IF NOT EXISTS ix_dim_date_month_start ON dw.dim_date (month_start);

-- ---------------------------------------------------------------- dim_person

CREATE TABLE IF NOT EXISTS dw.dim_person (
    person_key    bigint      GENERATED ALWAYS AS IDENTITY,
    identity_key  text        NOT NULL,  -- 'email:<normalised email>' or 'phone:<E.164 phone>'
    email         text,                  -- normalised (trimmed, lower-case)
    phone         text,                  -- E.164, e.g. +254712345678
    full_name     text,
    person_token  text        NOT NULL,  -- keyed pseudonym shown to analysts instead of contacts
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_dim_person PRIMARY KEY (person_key),
    CONSTRAINT uq_dim_person_identity_key UNIQUE (identity_key),
    CONSTRAINT uq_dim_person_person_token UNIQUE (person_token),
    CONSTRAINT ck_dim_person_contact CHECK (email IS NOT NULL OR phone IS NOT NULL),
    CONSTRAINT ck_dim_person_identity CHECK (
        identity_key = CASE WHEN email IS NOT NULL THEN 'email:' || email ELSE 'phone:' || phone END
    ),
    CONSTRAINT ck_dim_person_email CHECK (email = lower(btrim(email))),
    CONSTRAINT ck_dim_person_phone CHECK (phone ~ '^\+254[17][0-9]{8}$')
);
COMMENT ON TABLE dw.dim_person IS
    'One row per person. Identified by normalised email, or by normalised phone when there is no email. Holds personal data.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_dim_person_email ON dw.dim_person (email) WHERE email IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_dim_person_phone ON dw.dim_person (phone);

-- ---------------------------------------------------------------- dim_program (SCD Type 2)

CREATE TABLE IF NOT EXISTS dw.dim_program (
    program_key      bigint  GENERATED ALWAYS AS IDENTITY,
    program_lineage  text    NOT NULL,  -- stable id across renames, e.g. 'software-engineering'
    program_name     text    NOT NULL,  -- name in use during this version
    valid_from       date    NOT NULL,
    valid_to         date,              -- exclusive; NULL = still current
    is_current       boolean NOT NULL,
    CONSTRAINT pk_dim_program PRIMARY KEY (program_key),
    CONSTRAINT uq_dim_program_lineage_valid_from UNIQUE (program_lineage, valid_from),
    CONSTRAINT ck_dim_program_validity CHECK (valid_to IS NULL OR valid_to > valid_from),
    CONSTRAINT ck_dim_program_current CHECK (is_current = (valid_to IS NULL))
);
COMMENT ON TABLE dw.dim_program IS
    'Type 2 slowly changing dimension: one row per program name version. Group by program_lineage to treat renamed programs as one.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_dim_program_current
    ON dw.dim_program (program_lineage) WHERE is_current;

-- ---------------------------------------------------------------- dim_channel

CREATE TABLE IF NOT EXISTS dw.dim_channel (
    channel_key   bigint  GENERATED ALWAYS AS IDENTITY,
    channel_name  text    NOT NULL,  -- e.g. Facebook, Google Ads, Referral
    is_paid       boolean NOT NULL,  -- true when spend is recorded in campaigns.csv
    CONSTRAINT pk_dim_channel PRIMARY KEY (channel_key),
    CONSTRAINT uq_dim_channel_name UNIQUE (channel_name)
);
COMMENT ON TABLE dw.dim_channel IS 'One row per marketing channel (lead source after normalisation)';

-- ---------------------------------------------------------------- dim_campaign

CREATE TABLE IF NOT EXISTS dw.dim_campaign (
    campaign_key     bigint  GENERATED ALWAYS AS IDENTITY,
    campaign_name    text    NOT NULL,  -- canonical name, e.g. 'Facebook - Data Science'
    channel_key      bigint,            -- NULL only for the Unattributed member
    program_lineage  text,              -- program the campaign targets; NULL for brand or offline campaigns
    is_paid          boolean NOT NULL,
    CONSTRAINT pk_dim_campaign PRIMARY KEY (campaign_key),
    CONSTRAINT uq_dim_campaign_name UNIQUE (campaign_name),
    CONSTRAINT fk_dim_campaign_channel_key FOREIGN KEY (channel_key)
        REFERENCES dw.dim_channel (channel_key)
);
COMMENT ON TABLE dw.dim_campaign IS
    'One row per campaign (paid and offline), plus an Unattributed member for leads with no campaign';

CREATE INDEX IF NOT EXISTS ix_dim_campaign_channel_key ON dw.dim_campaign (channel_key);

INSERT INTO dw.dim_campaign (campaign_name, channel_key, program_lineage, is_paid)
VALUES ('Unattributed', NULL, NULL, false)
ON CONFLICT (campaign_name) DO NOTHING;

-- ---------------------------------------------------------------- dim_intake

CREATE TABLE IF NOT EXISTS dw.dim_intake (
    intake_key       bigint GENERATED ALWAYS AS IDENTITY,
    intake_code      text   NOT NULL,  -- YYYY-MM, as in intakes.csv
    start_date       date   NOT NULL,
    next_start_date  date,             -- start of the following intake; NULL for the last one
    CONSTRAINT pk_dim_intake PRIMARY KEY (intake_key),
    CONSTRAINT uq_dim_intake_code UNIQUE (intake_code),
    CONSTRAINT uq_dim_intake_start_date UNIQUE (start_date),
    CONSTRAINT ck_dim_intake_code CHECK (intake_code ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT ck_dim_intake_order CHECK (next_start_date IS NULL OR next_start_date > start_date)
);
COMMENT ON TABLE dw.dim_intake IS 'One row per intake (cohort start)';

-- ---------------------------------------------------------------- reference tables

CREATE TABLE IF NOT EXISTS dw.ref_fx_rate (
    currency     char(3)       NOT NULL,  -- ISO 4217
    valid_from   date          NOT NULL,
    rate_to_kes  numeric(12,4) NOT NULL,  -- KES per 1 unit of currency
    source       text          NOT NULL,
    CONSTRAINT pk_ref_fx_rate PRIMARY KEY (currency, valid_from),
    CONSTRAINT ck_ref_fx_rate_positive CHECK (rate_to_kes > 0),
    CONSTRAINT ck_ref_fx_rate_currency CHECK (currency ~ '^[A-Z]{3}$')
);
COMMENT ON TABLE dw.ref_fx_rate IS
    'Exchange rates to KES, effective-dated. The rate for a date is the row with the latest valid_from on or before it.';

CREATE TABLE IF NOT EXISTS dw.ref_program_fee (
    program_key     bigint        NOT NULL,
    effective_from  date          NOT NULL,
    fee_kes         numeric(14,2) NOT NULL,
    CONSTRAINT pk_ref_program_fee PRIMARY KEY (program_key, effective_from),
    CONSTRAINT fk_ref_program_fee_program_key FOREIGN KEY (program_key)
        REFERENCES dw.dim_program (program_key),
    CONSTRAINT ck_ref_program_fee_positive CHECK (fee_kes > 0)
);
COMMENT ON TABLE dw.ref_program_fee IS
    'Full program fee in KES from program_fees.csv, linked to the program name version it was published for';
