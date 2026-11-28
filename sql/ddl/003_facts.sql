-- Fact tables, one per business process: lead capture, application, payment, campaign spend.
-- Facts use the source system's id as primary key so loads can upsert and re-runs stay idempotent.

-- ---------------------------------------------------------------- fct_lead

CREATE TABLE IF NOT EXISTS dw.fct_lead (
    lead_id           text        NOT NULL,  -- Salesforce lead id
    person_key        bigint      NOT NULL,
    program_key       bigint      NOT NULL,  -- program version in effect on created_date
    campaign_key      bigint      NOT NULL,  -- Unattributed when the lead has no campaign
    channel_key       bigint      NOT NULL,  -- from the lead source
    intake_key        bigint,                -- first intake starting at least 14 days after created_date; NULL if none
    created_date_key  integer     NOT NULL,
    updated_at        timestamptz NOT NULL,  -- last Salesforce update (source time read as Africa/Nairobi)
    CONSTRAINT pk_fct_lead PRIMARY KEY (lead_id),
    CONSTRAINT fk_fct_lead_person_key FOREIGN KEY (person_key) REFERENCES dw.dim_person (person_key),
    CONSTRAINT fk_fct_lead_program_key FOREIGN KEY (program_key) REFERENCES dw.dim_program (program_key),
    CONSTRAINT fk_fct_lead_campaign_key FOREIGN KEY (campaign_key) REFERENCES dw.dim_campaign (campaign_key),
    CONSTRAINT fk_fct_lead_channel_key FOREIGN KEY (channel_key) REFERENCES dw.dim_channel (channel_key),
    CONSTRAINT fk_fct_lead_intake_key FOREIGN KEY (intake_key) REFERENCES dw.dim_intake (intake_key),
    CONSTRAINT fk_fct_lead_created_date_key FOREIGN KEY (created_date_key) REFERENCES dw.dim_date (date_key)
);
COMMENT ON TABLE dw.fct_lead IS
    'Grain: one row per lead record in the Salesforce export. Duplicate records for the same person are kept; queries pick the latest by updated_at.';

CREATE INDEX IF NOT EXISTS ix_fct_lead_person_key ON dw.fct_lead (person_key);
CREATE INDEX IF NOT EXISTS ix_fct_lead_program_key ON dw.fct_lead (program_key);
CREATE INDEX IF NOT EXISTS ix_fct_lead_campaign_key ON dw.fct_lead (campaign_key);
CREATE INDEX IF NOT EXISTS ix_fct_lead_channel_key ON dw.fct_lead (channel_key);
CREATE INDEX IF NOT EXISTS ix_fct_lead_intake_key ON dw.fct_lead (intake_key);
CREATE INDEX IF NOT EXISTS ix_fct_lead_created_date_key ON dw.fct_lead (created_date_key);

-- ---------------------------------------------------------------- fct_application

CREATE TABLE IF NOT EXISTS dw.fct_application (
    application_id     text     NOT NULL,  -- admissions tool id
    lead_id            text,               -- as given in the source; NULL or unmatched for some applications
    person_key         bigint   NOT NULL,
    program_key        bigint   NOT NULL,  -- program version in effect on applied_date
    intake_key         bigint   NOT NULL,  -- intake chosen on the application
    status             text     NOT NULL,
    applied_date_key   integer,            -- NULL when the source date was impossible (flagged in staging)
    decision_date_key  integer,            -- NULL while awaiting a decision
    is_admitted        boolean  GENERATED ALWAYS AS (status IN ('Admitted', 'Enrolled', 'Withdrawn')) STORED,
    is_enrolled        boolean  GENERATED ALWAYS AS (status = 'Enrolled') STORED,
    is_lead_matched    boolean  NOT NULL,  -- true when lead_id exists in fct_lead
    CONSTRAINT pk_fct_application PRIMARY KEY (application_id),
    CONSTRAINT fk_fct_application_person_key FOREIGN KEY (person_key) REFERENCES dw.dim_person (person_key),
    CONSTRAINT fk_fct_application_program_key FOREIGN KEY (program_key) REFERENCES dw.dim_program (program_key),
    CONSTRAINT fk_fct_application_intake_key FOREIGN KEY (intake_key) REFERENCES dw.dim_intake (intake_key),
    CONSTRAINT fk_fct_application_applied_date_key FOREIGN KEY (applied_date_key) REFERENCES dw.dim_date (date_key),
    CONSTRAINT fk_fct_application_decision_date_key FOREIGN KEY (decision_date_key) REFERENCES dw.dim_date (date_key),
    CONSTRAINT ck_fct_application_status CHECK (status IN ('Applied', 'Admitted', 'Enrolled', 'Rejected', 'Withdrawn')),
    CONSTRAINT ck_fct_application_decision_order CHECK (decision_date_key IS NULL OR decision_date_key >= applied_date_key)
);
COMMENT ON TABLE dw.fct_application IS
    'Grain: one row per application in the admissions tool. Admitted means offered a place: Admitted, Enrolled or Withdrawn.';

CREATE INDEX IF NOT EXISTS ix_fct_application_person_key ON dw.fct_application (person_key);
CREATE INDEX IF NOT EXISTS ix_fct_application_program_key ON dw.fct_application (program_key);
CREATE INDEX IF NOT EXISTS ix_fct_application_intake_key ON dw.fct_application (intake_key);
CREATE INDEX IF NOT EXISTS ix_fct_application_applied_date_key ON dw.fct_application (applied_date_key);
CREATE INDEX IF NOT EXISTS ix_fct_application_decision_date_key ON dw.fct_application (decision_date_key);

-- ---------------------------------------------------------------- fct_payment

CREATE TABLE IF NOT EXISTS dw.fct_payment (
    transaction_id    text          NOT NULL,  -- finance transaction id, de-duplicated
    application_id    text          NOT NULL,
    person_key        bigint        NOT NULL,
    program_key       bigint        NOT NULL,  -- copied from the application for star joins
    intake_key        bigint        NOT NULL,  -- copied from the application for star joins
    payment_date_key  integer       NOT NULL,
    amount_original   numeric(14,2) NOT NULL,  -- as paid, in the original currency; refunds negative
    currency          char(3)       NOT NULL,
    fx_rate           numeric(12,4) NOT NULL,  -- KES per unit of currency on payment_date
    amount_kes        numeric(14,2) NOT NULL,
    is_refund         boolean       NOT NULL,
    CONSTRAINT pk_fct_payment PRIMARY KEY (transaction_id),
    CONSTRAINT fk_fct_payment_application_id FOREIGN KEY (application_id) REFERENCES dw.fct_application (application_id),
    CONSTRAINT fk_fct_payment_person_key FOREIGN KEY (person_key) REFERENCES dw.dim_person (person_key),
    CONSTRAINT fk_fct_payment_program_key FOREIGN KEY (program_key) REFERENCES dw.dim_program (program_key),
    CONSTRAINT fk_fct_payment_intake_key FOREIGN KEY (intake_key) REFERENCES dw.dim_intake (intake_key),
    CONSTRAINT fk_fct_payment_payment_date_key FOREIGN KEY (payment_date_key) REFERENCES dw.dim_date (date_key),
    CONSTRAINT ck_fct_payment_currency CHECK (currency IN ('KES', 'USD')),
    CONSTRAINT ck_fct_payment_sign CHECK (
        (is_refund AND amount_original < 0) OR (NOT is_refund AND amount_original > 0)
    ),
    CONSTRAINT ck_fct_payment_kes CHECK (amount_kes = round(amount_original * fx_rate, 2))
);
COMMENT ON TABLE dw.fct_payment IS
    'Grain: one row per unique finance transaction. Refunds are negative and reduce collected revenue; they are never counted as payments.';

CREATE INDEX IF NOT EXISTS ix_fct_payment_application_id ON dw.fct_payment (application_id);
CREATE INDEX IF NOT EXISTS ix_fct_payment_person_key ON dw.fct_payment (person_key);
CREATE INDEX IF NOT EXISTS ix_fct_payment_program_key ON dw.fct_payment (program_key);
CREATE INDEX IF NOT EXISTS ix_fct_payment_intake_key ON dw.fct_payment (intake_key);
CREATE INDEX IF NOT EXISTS ix_fct_payment_payment_date_key ON dw.fct_payment (payment_date_key);

-- ---------------------------------------------------------------- fct_campaign_spend

CREATE TABLE IF NOT EXISTS dw.fct_campaign_spend (
    campaign_key      bigint        NOT NULL,
    month_date_key    integer       NOT NULL,  -- first day of the month
    spend_original    numeric(14,2) NOT NULL,
    currency          char(3)       NOT NULL,
    fx_rate           numeric(12,4) NOT NULL,
    spend_kes         numeric(14,2) NOT NULL,
    CONSTRAINT pk_fct_campaign_spend PRIMARY KEY (campaign_key, month_date_key),
    CONSTRAINT fk_fct_campaign_spend_campaign_key FOREIGN KEY (campaign_key) REFERENCES dw.dim_campaign (campaign_key),
    CONSTRAINT fk_fct_campaign_spend_month_date_key FOREIGN KEY (month_date_key) REFERENCES dw.dim_date (date_key),
    CONSTRAINT ck_fct_campaign_spend_month_start CHECK (month_date_key % 100 = 1),
    CONSTRAINT ck_fct_campaign_spend_currency CHECK (currency IN ('KES', 'USD')),
    CONSTRAINT ck_fct_campaign_spend_positive CHECK (spend_original >= 0),
    CONSTRAINT ck_fct_campaign_spend_kes CHECK (spend_kes = round(spend_original * fx_rate, 2))
);
COMMENT ON TABLE dw.fct_campaign_spend IS
    'Grain: one row per paid campaign per calendar month. Missing months are left missing, not filled with zero.';

CREATE INDEX IF NOT EXISTS ix_fct_campaign_spend_month_date_key ON dw.fct_campaign_spend (month_date_key);
