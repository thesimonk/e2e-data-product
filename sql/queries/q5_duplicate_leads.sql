-- Q5. Leads that are duplicates by normalised email; keep the most recently updated record.
--
-- Emails were normalised in the pipeline (trimmed, lower-case, +tags removed), and every lead
-- with the same normalised email points to the same person. ROW_NUMBER ranks each person's
-- leads by updated_at, newest first; rank 1 is the record to keep. Ties on updated_at are broken
-- by lead_id so the result is the same on every run.

WITH ranked AS (
    SELECT p.email,
           l.lead_id,
           l.updated_at,
           count(*) OVER (PARTITION BY p.email) AS records_for_email,
           row_number() OVER (
               PARTITION BY p.email
               ORDER BY l.updated_at DESC, l.lead_id DESC
           ) AS recency_rank
    FROM dw.fct_lead l
    JOIN dw.dim_person p USING (person_key)
    WHERE p.email IS NOT NULL
)
SELECT email,
       lead_id,
       updated_at,
       records_for_email,
       recency_rank,
       recency_rank = 1 AS keep
FROM ranked
WHERE records_for_email > 1
ORDER BY email, recency_rank;
