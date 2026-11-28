-- Q3. Collected revenue versus expected fees per intake, net of refunds, in KES.
--
-- Definitions:
--   expected_kes     full program fee for every Enrolled application in the intake. The fee is
--                    the one in effect when the student applied, for the program name they
--                    applied under (dw.ref_program_fee is keyed by program name version).
--                    Students who applied for Software Engineering before the 2026-03-01
--                    rename owe 200,000 KES even when their intake starts after it; those who
--                    applied for Full-Stack Software Engineering owe 210,000. The payments
--                    confirm this: all 119 March-intake students who applied before the
--                    rename paid 200,000.
--   collected_kes    all payments minus all refunds for applications in the intake
--     = collected_from_enrolled_kes   paid net by Enrolled applications
--     + kept_from_withdrawals_kes     paid net by students who later withdrew (what was not
--                                     refunded). This is why collected can exceed expected.
--   outstanding_kes  for each Enrolled application, fee minus what it has paid net, summed
--                    over the intake. Shortfalls under 5 KES count as paid: they come from
--                    converting USD instalments at 129 KES and rounding each to the cent
--                    (largest seen 1.14 KES; the smallest real shortfall is about 10,000 KES).
--   collected_pct    collected_from_enrolled_kes as a share of expected_kes
-- All amounts are in KES; USD was converted at the rate stored on each payment.

WITH net_paid AS (
    SELECT application_id, sum(amount_kes) AS net_kes
    FROM dw.fct_payment
    GROUP BY 1
),
applications AS (
    SELECT a.intake_key,
           a.is_enrolled,
           (SELECT f.fee_kes
              FROM dw.ref_program_fee f
             WHERE f.program_key = a.program_key
               AND f.effective_from <= coalesce(ad.full_date, i.start_date)
             ORDER BY f.effective_from DESC
             LIMIT 1) AS fee_kes,
           coalesce(np.net_kes, 0) AS net_kes
    FROM dw.fct_application a
    JOIN dw.dim_intake i USING (intake_key)
    LEFT JOIN dw.dim_date ad ON ad.date_key = a.applied_date_key
    LEFT JOIN net_paid np USING (application_id)
),
by_intake AS (
    SELECT intake_key,
           count(*) FILTER (WHERE is_enrolled) AS enrolled,
           sum(fee_kes) FILTER (WHERE is_enrolled) AS expected_kes,
           sum(net_kes) AS collected_kes,
           sum(net_kes) FILTER (WHERE is_enrolled) AS collected_from_enrolled_kes,
           sum(net_kes) FILTER (WHERE NOT is_enrolled) AS kept_from_withdrawals_kes,
           sum(CASE WHEN fee_kes - net_kes < 5 THEN 0 ELSE fee_kes - net_kes END)
               FILTER (WHERE is_enrolled) AS outstanding_kes
    FROM applications
    GROUP BY 1
)
SELECT i.intake_code,
       i.start_date,
       b.enrolled,
       coalesce(b.expected_kes, 0)                AS expected_kes,
       coalesce(b.collected_kes, 0)               AS collected_kes,
       coalesce(b.collected_from_enrolled_kes, 0) AS collected_from_enrolled_kes,
       coalesce(b.kept_from_withdrawals_kes, 0)   AS kept_from_withdrawals_kes,
       coalesce(b.outstanding_kes, 0)             AS outstanding_kes,
       round(100.0 * b.collected_from_enrolled_kes / nullif(b.expected_kes, 0), 1)
                                                  AS collected_pct
FROM by_intake b
JOIN dw.dim_intake i USING (intake_key)
ORDER BY i.start_date;
