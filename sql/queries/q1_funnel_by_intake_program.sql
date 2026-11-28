-- Q1. Admissions funnel by intake and program: leads -> applications -> admitted -> paid,
-- with the conversion rate of each step.
--
-- Definitions (also in docs/user_guide.md):
--   leads         distinct people with a lead attributed to the intake (first intake starting
--                 at least 14 days after the lead was created) for the program
--   applications  applications for the intake and program (one per person in this data)
--   admitted      applications offered a place: Admitted, Enrolled or Withdrawn
--   paid          applications whose payments minus refunds are above zero
-- Programs are grouped by lineage, so "Software Engineering" and its later name
-- "Full-Stack Software Engineering" count as one program, shown under the current name.
-- Leads and applications are attributed to intakes separately (leads by the 14-day rule,
-- applications by the intake chosen), so applications / leads is a conversion ratio, not a
-- strict subset.

WITH program_name AS (
    SELECT program_lineage, program_name
    FROM dw.dim_program
    WHERE is_current
),
leads AS (
    SELECT l.intake_key, p.program_lineage, count(DISTINCT l.person_key) AS leads
    FROM dw.fct_lead l
    JOIN dw.dim_program p USING (program_key)
    WHERE l.intake_key IS NOT NULL
    GROUP BY 1, 2
),
net_paid AS (
    SELECT application_id, sum(amount_kes) AS net_kes
    FROM dw.fct_payment
    GROUP BY 1
),
applications AS (
    SELECT a.intake_key,
           p.program_lineage,
           count(*) AS applications,
           count(*) FILTER (WHERE a.is_admitted) AS admitted,
           count(*) FILTER (WHERE np.net_kes > 0) AS paid
    FROM dw.fct_application a
    JOIN dw.dim_program p USING (program_key)
    LEFT JOIN net_paid np USING (application_id)
    GROUP BY 1, 2
),
funnel AS (
    SELECT coalesce(l.intake_key, a.intake_key) AS intake_key,
           coalesce(l.program_lineage, a.program_lineage) AS program_lineage,
           coalesce(l.leads, 0) AS leads,
           coalesce(a.applications, 0) AS applications,
           coalesce(a.admitted, 0) AS admitted,
           coalesce(a.paid, 0) AS paid
    FROM leads l
    FULL JOIN applications a USING (intake_key, program_lineage)
)
SELECT i.intake_code,
       pn.program_name,
       f.leads,
       f.applications,
       f.admitted,
       f.paid,
       round(100.0 * f.applications / nullif(f.leads, 0), 1)     AS lead_to_application_pct,
       round(100.0 * f.admitted / nullif(f.applications, 0), 1)  AS application_to_admitted_pct,
       round(100.0 * f.paid / nullif(f.admitted, 0), 1)          AS admitted_to_paid_pct,
       round(100.0 * f.paid / nullif(f.leads, 0), 1)             AS lead_to_paid_pct
FROM funnel f
JOIN dw.dim_intake i USING (intake_key)
JOIN program_name pn USING (program_lineage)
ORDER BY i.start_date, pn.program_name;
