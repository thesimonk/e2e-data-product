-- Access control and privacy (see docs/governance.md).
--
-- Group roles (NOLOGIN): people get a login role that is a member of one of these.
--   analyst                  funnel and marketing numbers, people only as pseudonymous tokens
--   finance_analyst          everything analyst has, plus payments and fees
--   data_protection_officer  can re-identify a token, and every use is logged
-- Personal data (names, emails, phones) stays in dw.dim_person and the raw/staging layers,
-- which none of these roles can read.

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['analyst', 'finance_analyst', 'data_protection_officer'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
    IF NOT pg_has_role('finance_analyst', 'analyst', 'MEMBER') THEN
        GRANT analyst TO finance_analyst;
    END IF;
END $$;

CREATE SCHEMA IF NOT EXISTS analyst;
COMMENT ON SCHEMA analyst IS 'Pseudonymised views for analysts: no names, emails or phones';

-- Views run with their owner's rights, so analysts read these without any access to dw.
CREATE OR REPLACE VIEW analyst.leads AS
SELECT l.lead_id, p.person_token, pr.program_lineage, pr.program_name, c.campaign_name,
       ch.channel_name, i.intake_code, d.full_date AS created_date
FROM dw.fct_lead l
JOIN dw.dim_person p USING (person_key)
JOIN dw.dim_program pr USING (program_key)
JOIN dw.dim_campaign c USING (campaign_key)
JOIN dw.dim_channel ch ON ch.channel_key = l.channel_key
JOIN dw.dim_date d ON d.date_key = l.created_date_key
LEFT JOIN dw.dim_intake i USING (intake_key);

CREATE OR REPLACE VIEW analyst.applications AS
SELECT a.application_id, p.person_token, pr.program_lineage, pr.program_name, i.intake_code,
       a.status, a.is_admitted, a.is_enrolled, ad.full_date AS applied_date,
       dd.full_date AS decision_date
FROM dw.fct_application a
JOIN dw.dim_person p USING (person_key)
JOIN dw.dim_program pr USING (program_key)
JOIN dw.dim_intake i USING (intake_key)
LEFT JOIN dw.dim_date ad ON ad.date_key = a.applied_date_key
LEFT JOIN dw.dim_date dd ON dd.date_key = a.decision_date_key;

-- Finance only
CREATE OR REPLACE VIEW analyst.payments AS
SELECT y.transaction_id, y.application_id, p.person_token, i.intake_code, pr.program_lineage,
       d.full_date AS payment_date, y.amount_original, y.currency, y.amount_kes, y.is_refund
FROM dw.fct_payment y
JOIN dw.dim_person p USING (person_key)
JOIN dw.dim_program pr USING (program_key)
JOIN dw.dim_intake i USING (intake_key)
JOIN dw.dim_date d ON d.date_key = y.payment_date_key;

REVOKE ALL ON ALL TABLES IN SCHEMA analyst, mart FROM PUBLIC;
GRANT USAGE ON SCHEMA analyst, mart TO analyst;
GRANT SELECT ON analyst.leads, analyst.applications TO analyst;
GRANT SELECT ON mart.lead_funnel_daily, mart.channel_month, mart.channel_month_program TO analyst;
-- money per student: payments and fees
GRANT SELECT ON analyst.payments, mart.application_outcome, mart.payment_daily
    TO finance_analyst;

-- ---------------------------------------------------------------- re-identification

CREATE TABLE IF NOT EXISTS ops.reidentification_log (
    log_id        bigint      GENERATED ALWAYS AS IDENTITY,
    person_token  text        NOT NULL,
    requested_by  text        NOT NULL,
    reason        text        NOT NULL,
    requested_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_reidentification_log PRIMARY KEY (log_id),
    CONSTRAINT ck_reidentification_log_reason CHECK (length(btrim(reason)) >= 10)
);
COMMENT ON TABLE ops.reidentification_log IS
    'Every re-identification of a pseudonymous token: who, when and why. Append-only.';

-- Runs with the owner's rights (SECURITY DEFINER) so the caller needs no access to dw.
-- Writes the log row first; the lookup and the log commit or fail together.
CREATE OR REPLACE FUNCTION ops.reidentify(token text, reason text)
RETURNS TABLE (email text, phone text, full_name text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, ops, dw AS $$
BEGIN
    INSERT INTO ops.reidentification_log (person_token, requested_by, reason)
    VALUES (token, session_user, reason);
    RETURN QUERY
        SELECT p.email, p.phone, p.full_name FROM dw.dim_person p WHERE p.person_token = token;
END $$;

REVOKE ALL ON FUNCTION ops.reidentify(text, text) FROM PUBLIC;
GRANT USAGE ON SCHEMA ops TO data_protection_officer;
GRANT EXECUTE ON FUNCTION ops.reidentify(text, text) TO data_protection_officer;
GRANT SELECT ON ops.reidentification_log TO data_protection_officer;
