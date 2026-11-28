-- Q2. Cost per lead and cost per enrolled student by paid channel and month, with a
-- 3-month rolling figure.
--
-- Definitions:
--   spend_kes          campaign spend in the month, converted to KES
--   leads              distinct people whose lead came through the channel in the month
--   enrolled           paid applications (payments minus refunds above zero) whose first
--                      payment was in the month, credited to the channel of the applicant's
--                      lead (the application's own lead, else the person's first lead)
--   cost_per_lead      spend_kes / leads
--   cost_per_enrolled  spend_kes / enrolled
--   rolling_3m_*       total spend over the month and the two before it, divided by total
--                      leads (or enrolled) over the same three months. A ratio of sums, so a
--                      quiet month does not swing the average.
-- Missing campaign-months are not filled; a channel-month with a missing campaign row shows
-- lower spend than was really spent.

WITH months AS (
    SELECT DISTINCT month_start FROM dw.dim_date
    WHERE month_start BETWEEN (SELECT min(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
                          AND (SELECT max(to_date(month_date_key::text, 'YYYYMMDD'))
                               FROM dw.fct_campaign_spend)
),
paid_channels AS (
    SELECT channel_key, channel_name FROM dw.dim_channel WHERE is_paid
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
first_lead AS (
    SELECT DISTINCT ON (person_key) person_key, channel_key
    FROM dw.fct_lead
    ORDER BY person_key, created_date_key, lead_id
),
application_channel AS (
    SELECT a.application_id, coalesce(own.channel_key, fl.channel_key) AS channel_key
    FROM dw.fct_application a
    LEFT JOIN dw.fct_lead own ON own.lead_id = a.lead_id
    LEFT JOIN first_lead fl ON fl.person_key = a.person_key
),
paid_applications AS (
    SELECT application_id,
           sum(amount_kes) AS net_kes,
           min(payment_date_key) FILTER (WHERE NOT is_refund) AS first_payment_key
    FROM dw.fct_payment
    GROUP BY 1
),
enrolled_by_month AS (
    SELECT ac.channel_key, d.month_start, count(*) AS enrolled
    FROM paid_applications pa
    JOIN application_channel ac USING (application_id)
    JOIN dw.dim_date d ON d.date_key = pa.first_payment_key
    WHERE pa.net_kes > 0
    GROUP BY 1, 2
),
monthly AS (
    SELECT pc.channel_name, m.month_start,
           coalesce(s.spend_kes, 0) AS spend_kes,
           coalesce(l.leads, 0) AS leads,
           coalesce(e.enrolled, 0) AS enrolled
    FROM paid_channels pc
    CROSS JOIN months m
    LEFT JOIN spend s ON s.channel_key = pc.channel_key AND s.month_start = m.month_start
    LEFT JOIN leads l ON l.channel_key = pc.channel_key AND l.month_start = m.month_start
    LEFT JOIN enrolled_by_month e
           ON e.channel_key = pc.channel_key AND e.month_start = m.month_start
),
rolling AS (
    SELECT *,
           sum(spend_kes) OVER w AS spend_3m,
           sum(leads)     OVER w AS leads_3m,
           sum(enrolled)  OVER w AS enrolled_3m
    FROM monthly
    WINDOW w AS (PARTITION BY channel_name ORDER BY month_start
                 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
)
SELECT channel_name,
       month_start,
       spend_kes,
       leads,
       enrolled,
       round(spend_kes / nullif(leads, 0), 2)       AS cost_per_lead_kes,
       round(spend_kes / nullif(enrolled, 0), 2)    AS cost_per_enrolled_kes,
       round(spend_3m / nullif(leads_3m, 0), 2)     AS rolling_3m_cost_per_lead_kes,
       round(spend_3m / nullif(enrolled_3m, 0), 2)  AS rolling_3m_cost_per_enrolled_kes
FROM rolling
ORDER BY channel_name, month_start;
