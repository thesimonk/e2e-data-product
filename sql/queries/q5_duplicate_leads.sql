-- Q5. Leads that are duplicates by normalised email; keep the most recently updated record.
--
-- Emails were normalised in the pipeline (trimmed, lower-case, +tags removed), and every lead
-- with the same normalised email points to the same person, so "same email" is "same
-- person_key" here. Grouping on the integer key is cheaper than on the email text, and keeping
-- only people with more than one lead before ranking avoids sorting the whole lead table
-- (3.7 s to 1.5 s on 1M leads, see docs/performance.md).
--
-- ROW_NUMBER ranks each person's leads by updated_at, newest first; rank 1 is the record to
-- keep. Ties on updated_at are broken by lead_id so the result is the same on every run.

WITH duplicated_people AS (
    SELECT person_key
    FROM dw.fct_lead
    GROUP BY person_key
    HAVING count(*) > 1
),
ranked AS (
    SELECT p.email,
           l.lead_id,
           l.updated_at,
           count(*) OVER (PARTITION BY l.person_key) AS records_for_email,
           row_number() OVER (
               PARTITION BY l.person_key
               ORDER BY l.updated_at DESC, l.lead_id DESC
           ) AS recency_rank
    FROM duplicated_people d
    JOIN dw.fct_lead l USING (person_key)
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
ORDER BY email, recency_rank;
