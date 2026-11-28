-- Q4. For each person: days from first lead to application to first payment.
-- Reported as the median and 90th percentile by program.
--
-- Definitions:
--   first lead     earliest lead created_date for the person
--   application    the person's application date (one application per person in this data);
--                  applications whose applied date was impossible in the source are left out
--   first payment  earliest payment on the application that is not a refund
-- Each step is measured for everyone who has both of its dates, so the three counts differ.
-- Program is the program of the application, grouped by lineage under its current name.

WITH first_lead AS (
    SELECT person_key, min(created_date_key) AS first_lead_key
    FROM dw.fct_lead
    GROUP BY 1
),
first_payment AS (
    SELECT application_id, min(payment_date_key) AS first_payment_key
    FROM dw.fct_payment
    WHERE NOT is_refund
    GROUP BY 1
),
durations AS (
    SELECT p.program_lineage,
           ad.full_date - ld.full_date AS lead_to_application_days,
           pd.full_date - ad.full_date AS application_to_payment_days,
           pd.full_date - ld.full_date AS lead_to_payment_days
    FROM dw.fct_application a
    JOIN dw.dim_program p USING (program_key)
    JOIN dw.dim_date ad ON ad.date_key = a.applied_date_key
    LEFT JOIN first_lead fl USING (person_key)
    LEFT JOIN dw.dim_date ld ON ld.date_key = fl.first_lead_key
    LEFT JOIN first_payment fp USING (application_id)
    LEFT JOIN dw.dim_date pd ON pd.date_key = fp.first_payment_key
)
SELECT pn.program_name,
       count(d.lead_to_application_days) AS people_lead_to_application,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY d.lead_to_application_days)
           AS median_lead_to_application_days,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY d.lead_to_application_days)
           AS p90_lead_to_application_days,
       count(d.application_to_payment_days) AS people_application_to_payment,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY d.application_to_payment_days)
           AS median_application_to_payment_days,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY d.application_to_payment_days)
           AS p90_application_to_payment_days,
       count(d.lead_to_payment_days) AS people_lead_to_payment,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY d.lead_to_payment_days)
           AS median_lead_to_payment_days,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY d.lead_to_payment_days)
           AS p90_lead_to_payment_days
FROM durations d
JOIN dw.dim_program pn ON pn.program_lineage = d.program_lineage AND pn.is_current
GROUP BY pn.program_name
ORDER BY pn.program_name;
