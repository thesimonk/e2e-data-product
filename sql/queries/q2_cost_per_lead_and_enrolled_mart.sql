-- Q2, tuned. Same result as q2_cost_per_lead_and_enrolled.sql, read from the
-- mart.channel_month materialised view (refreshed at the end of every pipeline run) instead of
-- aggregating a million lead rows and every payment on each request.
-- Definitions are in q2_cost_per_lead_and_enrolled.sql; tests check both return the same rows.

WITH rolling AS (
    SELECT channel_name, month_start, spend_kes, leads, enrolled,
           sum(spend_kes) OVER w AS spend_3m,
           sum(leads)     OVER w AS leads_3m,
           sum(enrolled)  OVER w AS enrolled_3m
    FROM mart.channel_month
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
