-- Scale the warehouse for performance testing by copying every person, lead, application and
-- payment {copies} times with new ids. Dates, programs, channels, statuses and amounts are kept,
-- so the data has the same shape and the query plans are realistic.
--
-- Run ONLY in a dedicated performance database, once, after one normal pipeline run.
-- Use `python scripts/perf.py generate --copies 49`, which fills in {copies}.
-- With the delivered data, copies=49 gives 20,000 x 50 = 1,000,000 leads.
-- Deterministic: the same input and copies value always produce the same rows.

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM dw.fct_lead WHERE lead_id LIKE 'G%-%') THEN
        RAISE EXCEPTION 'volume already generated in this database; start from a fresh one';
    END IF;
END $$;

CREATE TEMP TABLE copy_no AS SELECT generate_series(1, {copies}) AS k;

-- the people that exist before copying, and the identity each copy will get
CREATE TEMP TABLE person_copy AS
SELECT p.person_key AS original_key,
       c.k,
       CASE WHEN p.email IS NOT NULL THEN 'g' || c.k || '.' || p.email END AS email,
       CASE WHEN p.email IS NOT NULL THEN p.phone
            -- phone-only people need a new phone per copy: +2547 and 8 digits from k and key
            ELSE '+2547' || lpad((c.k * 1000000 + p.person_key)::text, 8, '0') END AS phone,
       p.full_name
FROM dw.dim_person p
CROSS JOIN copy_no c;

ALTER TABLE person_copy ADD COLUMN identity_key text;
UPDATE person_copy
SET identity_key = CASE WHEN email IS NOT NULL THEN 'email:' || email ELSE 'phone:' || phone END;

-- synthetic copies get a unique placeholder token (they are not real people)
INSERT INTO dw.dim_person (identity_key, email, phone, full_name, person_token)
SELECT identity_key, email, phone, full_name, 'perf-' || md5(identity_key) FROM person_copy;

CREATE TEMP TABLE person_map AS
SELECT pc.original_key, pc.k, p.person_key AS copy_key
FROM person_copy pc
JOIN dw.dim_person p USING (identity_key);
CREATE INDEX ON person_map (original_key);
ANALYZE person_map;

INSERT INTO dw.fct_lead (lead_id, person_key, program_key, campaign_key, channel_key, intake_key,
                         created_date_key, updated_at)
SELECT 'G' || m.k || '-' || l.lead_id, m.copy_key, l.program_key, l.campaign_key, l.channel_key,
       l.intake_key, l.created_date_key, l.updated_at
FROM dw.fct_lead l
JOIN person_map m ON m.original_key = l.person_key;

INSERT INTO dw.fct_application (application_id, lead_id, person_key, program_key, intake_key,
                                status, applied_date_key, decision_date_key, is_lead_matched)
SELECT 'G' || m.k || '-' || a.application_id,
       CASE WHEN a.is_lead_matched THEN 'G' || m.k || '-' || a.lead_id ELSE a.lead_id END,
       m.copy_key, a.program_key, a.intake_key, a.status, a.applied_date_key,
       a.decision_date_key, a.is_lead_matched
FROM dw.fct_application a
JOIN person_map m ON m.original_key = a.person_key;

INSERT INTO dw.fct_payment (transaction_id, application_id, person_key, program_key, intake_key,
                            payment_date_key, amount_original, currency, fx_rate, amount_kes,
                            is_refund)
SELECT 'G' || m.k || '-' || y.transaction_id, 'G' || m.k || '-' || y.application_id,
       m.copy_key, y.program_key, y.intake_key, y.payment_date_key, y.amount_original,
       y.currency, y.fx_rate, y.amount_kes, y.is_refund
FROM dw.fct_payment y
JOIN person_map m ON m.original_key = y.person_key;
