# Small test fixture

A few hand-written rows per source, each seeding a problem found in the real extracts.
Files use CRLF line endings like the real ones. Expected results with as-of date 2026-11-20:

| File | Rows | Seeded problems | Expected |
| --- | --- | --- | --- |
| leads.csv | 8 | duplicate person via +tag email (L-001/L-002), no email (L-003, L-006), MM-DD date (L-004), text date (L-005), unknown program (L-007), every campaign format | 7 staged, 1 rejected (UNKNOWN_PROGRAM) |
| applications.csv | 6 | mixed-case status, renamed program before/after 2026-03-01, unknown lead (APP-4), future applied date (APP-5) | 6 staged, APP-5 applied date blanked |
| payments.csv | 7 | case-only duplicate (T-2), USD, refund (T-5), unknown student (T-6) | 5 staged, 2 rejected |
| campaigns.csv | 4 | Ksh / KSh. / $ / USD spend text, blank currency, missing months | 4 staged |

People: Ann (L-001, L-002, APP-1), Brian (L-003 borrows APP-2's email), Cate, Dan, Eve (phone
only), Gary, Hope (application only) = 7.
