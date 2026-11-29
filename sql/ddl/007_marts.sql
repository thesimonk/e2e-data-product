-- Marts: pre-aggregated materialised views for the analytical queries and the dashboard.
--
-- Refreshed by the pipeline at the end of every successful run, inside the run's transaction
-- (REFRESH ... CONCURRENTLY), so they change at the same moment as the warehouse and readers
-- are never blocked. They are never staler than the last pipeline run.
-- CONCURRENTLY needs a unique index on each view, hence the uq_ indexes below.

CREATE SCHEMA IF NOT EXISTS mart;
COMMENT ON SCHEMA mart IS 'Pre-aggregated materialised views read by queries and the dashboard';

-- ---------------------------------------------------------------- application_outcome
-- One row per application with everything the funnel, revenue and timing views need, so they
-- do not re-aggregate the payment and lead facts on every request.

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.application_outcome AS
WITH first_lead AS (
    SELECT DISTINCT ON (person_key) person_key, channel_key, created_date_key
    FROM dw.fct_lead
    ORDER BY person_key, created_date_key, lead_id
),
payments AS (
    SELECT application_id,
           sum(amount_kes) AS net_kes,
           min(payment_date_key) FILTER (WHERE NOT is_refund) AS first_payment_key
    FROM dw.fct_payment
    GROUP BY 1
)
SELECT a.application_id,
       a.person_key,
       a.intake_key,
       p.program_lineage,
       a.program_key,
       coalesce(own.channel_key, fl.channel_key) AS channel_key,
       a.status,
       a.is_admitted,
       a.is_enrolled,
       ad.full_date AS applied_date,
       ld.full_date AS first_lead_date,
       pd.full_date AS first_payment_date,
       coalesce(pay.net_kes, 0) AS net_kes,
       coalesce(pay.net_kes, 0) > 0 AS is_paid,
       -- fee for the program name applied under, in force on the applied date (or intake
       -- start when the applied date was blanked); same rule as q3
       (SELECT f.fee_kes FROM dw.ref_program_fee f
         WHERE f.program_key = a.program_key
           AND f.effective_from <= coalesce(ad.full_date, i.start_date)
         ORDER BY f.effective_from DESC LIMIT 1) AS fee_kes
FROM dw.fct_application a
JOIN dw.dim_intake i USING (intake_key)
JOIN dw.dim_program p USING (program_key)
LEFT JOIN dw.fct_lead own ON own.lead_id = a.lead_id
LEFT JOIN first_lead fl ON fl.person_key = a.person_key
LEFT JOIN dw.dim_date ad ON ad.date_key = a.applied_date_key
LEFT JOIN dw.dim_date ld ON ld.date_key = fl.created_date_key
LEFT JOIN payments pay USING (application_id)
LEFT JOIN dw.dim_date pd ON pd.date_key = pay.first_payment_key
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS uq_application_outcome
    ON mart.application_outcome (application_id);
CREATE INDEX IF NOT EXISTS ix_application_outcome_intake_program
    ON mart.application_outcome (intake_key, program_lineage);

-- ---------------------------------------------------------------- channel_month
-- Spend, leads and enrolled students per paid channel per month: everything cost per lead and
-- cost per enrolled student need. Months with no spend row are present with zero spend.

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.channel_month AS
WITH months AS (
    SELECT DISTINCT month_start FROM dw.dim_date
    WHERE month_start BETWEEN (SELECT min(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
                          AND (SELECT max(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
),
spend AS (
    SELECT c.channel_key, to_date(s.month_date_key::text, 'YYYYMMDD') AS month_start,
           sum(s.spend_kes) AS spend_kes
    FROM dw.fct_campaign_spend s
    JOIN dw.dim_campaign c USING (campaign_key)
    GROUP BY 1, 2
),
leads AS (
    SELECT l.channel_key, d.month_start, count(DISTINCT l.person_key) AS leads
    FROM dw.fct_lead l
    JOIN dw.dim_date d ON d.date_key = l.created_date_key
    GROUP BY 1, 2
),
enrolled AS (
    SELECT channel_key, date_trunc('month', first_payment_date)::date AS month_start,
           count(*) AS enrolled
    FROM mart.application_outcome
    WHERE is_paid
    GROUP BY 1, 2
)
SELECT ch.channel_key,
       ch.channel_name,
       m.month_start,
       coalesce(s.spend_kes, 0) AS spend_kes,
       coalesce(l.leads, 0) AS leads,
       coalesce(e.enrolled, 0) AS enrolled
FROM dw.dim_channel ch
CROSS JOIN months m
LEFT JOIN spend s ON s.channel_key = ch.channel_key AND s.month_start = m.month_start
LEFT JOIN leads l ON l.channel_key = ch.channel_key AND l.month_start = m.month_start
LEFT JOIN enrolled e ON e.channel_key = ch.channel_key AND e.month_start = m.month_start
WHERE ch.is_paid
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS uq_channel_month ON mart.channel_month (channel_key, month_start);

-- ---------------------------------------------------------------- lead_funnel_daily
-- Leads for the funnel, pre-counted per intake, program, channel and day. A lead is a person
-- interested in an intake and program (sql/queries/q1), counted on the day of their first lead
-- for it and under that lead's channel. A person interested in two intakes counts in each, so
-- every total is a plain sum and the funnel reads a few thousand rows instead of every lead.

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.lead_funnel_daily AS
WITH first_lead AS (
    SELECT DISTINCT ON (l.person_key, l.intake_key, p.program_lineage)
           l.intake_key, p.program_lineage, l.channel_key, d.full_date AS first_lead_date
    FROM dw.fct_lead l
    JOIN dw.dim_program p USING (program_key)
    JOIN dw.dim_date d ON d.date_key = l.created_date_key
    WHERE l.intake_key IS NOT NULL
    ORDER BY l.person_key, l.intake_key, p.program_lineage, l.created_date_key, l.lead_id
)
SELECT intake_key, program_lineage, channel_key, first_lead_date, count(*) AS leads
FROM first_lead
GROUP BY 1, 2, 3, 4
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS uq_lead_funnel_daily
    ON mart.lead_funnel_daily (intake_key, program_lineage, channel_key, first_lead_date);

-- ---------------------------------------------------------------- channel_month_program
-- channel_month split by the program a campaign, lead or student belongs to. Used when the
-- dashboard filters by program. Brand-awareness spend has no program (program_lineage NULL), so
-- it only appears in the unfiltered totals in channel_month.

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.channel_month_program AS
WITH months AS (
    SELECT DISTINCT month_start FROM dw.dim_date
    WHERE month_start BETWEEN (SELECT min(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
                          AND (SELECT max(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
),
programs AS (
    SELECT DISTINCT program_lineage FROM dw.dim_program
),
spend AS (
    SELECT c.channel_key, c.program_lineage,
           to_date(s.month_date_key::text, 'YYYYMMDD') AS month_start,
           sum(s.spend_kes) AS spend_kes
    FROM dw.fct_campaign_spend s
    JOIN dw.dim_campaign c USING (campaign_key)
    WHERE c.program_lineage IS NOT NULL
    GROUP BY 1, 2, 3
),
leads AS (
    SELECT l.channel_key, p.program_lineage, d.month_start,
           count(DISTINCT l.person_key) AS leads
    FROM dw.fct_lead l
    JOIN dw.dim_program p USING (program_key)
    JOIN dw.dim_date d ON d.date_key = l.created_date_key
    GROUP BY 1, 2, 3
),
enrolled AS (
    SELECT channel_key, program_lineage,
           date_trunc('month', first_payment_date)::date AS month_start, count(*) AS enrolled
    FROM mart.application_outcome
    WHERE is_paid
    GROUP BY 1, 2, 3
)
SELECT ch.channel_key,
       ch.channel_name,
       pr.program_lineage,
       m.month_start,
       coalesce(s.spend_kes, 0) AS spend_kes,
       coalesce(l.leads, 0) AS leads,
       coalesce(e.enrolled, 0) AS enrolled
FROM dw.dim_channel ch
CROSS JOIN programs pr
CROSS JOIN months m
LEFT JOIN spend s ON (s.channel_key, s.program_lineage, s.month_start)
                   = (ch.channel_key, pr.program_lineage, m.month_start)
LEFT JOIN leads l ON (l.channel_key, l.program_lineage, l.month_start)
                   = (ch.channel_key, pr.program_lineage, m.month_start)
LEFT JOIN enrolled e ON (e.channel_key, e.program_lineage, e.month_start)
                      = (ch.channel_key, pr.program_lineage, m.month_start)
WHERE ch.is_paid
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS uq_channel_month_program
    ON mart.channel_month_program (channel_key, program_lineage, month_start);

-- ---------------------------------------------------------------- payment_daily
-- Payments and refunds per day, intake, program and whether the student is Enrolled. Small
-- enough to filter by any date range instantly; used for cash collected in a period.

CREATE MATERIALIZED VIEW IF NOT EXISTS mart.payment_daily AS
SELECT d.full_date AS payment_date,
       a.intake_key,
       a.program_lineage,
       a.is_enrolled,
       coalesce(sum(y.amount_kes) FILTER (WHERE NOT y.is_refund), 0) AS paid_kes,
       coalesce(sum(y.amount_kes) FILTER (WHERE y.is_refund), 0) AS refunded_kes
FROM dw.fct_payment y
JOIN dw.dim_date d ON d.date_key = y.payment_date_key
JOIN mart.application_outcome a USING (application_id)
GROUP BY 1, 2, 3, 4
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_daily
    ON mart.payment_daily (payment_date, intake_key, program_lineage, is_enrolled);
