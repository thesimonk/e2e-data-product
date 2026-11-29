# Finance's 6% gap versus the cohort-retention chart

**Investigate the gap first, today, but only as far as explaining it.** A revenue number Finance
does not trust undermines the whole dashboard, and the cause is usually a definition, not a bug.
I would reconcile her spreadsheet line by line for the May 2026 intake: transaction ids in hers
but not ours (duplicates and unmatched payments, both in `ops.rejects`), refunds, and the USD
rate. One likely answer is already visible: our May figure is KES 107.2M net. Adding back the
duplicate rows we removed (KES 3.8M) and the refunds we subtract (KES 3.2M) gives 114.1M,
which makes ours exactly 6.1% lower.

**To Finance:** "I'm reconciling now and will show you every difference today. If we are wrong,
we fix it. If it is duplicates or refunds, let's agree the business definition and label it on
the dashboard."

**To the Admissions Director:** "Your retention chart is coming. I need half a day first to
settle a revenue question, because both depend on the same payment data. You will have a first
version on Thursday to check before Friday."

**How I decide.** Trust in existing numbers comes before new features, and this one touches
Finance's books and leadership. The reconciliation is small and time-boxed, and the retention
chart reuses the existing marts, so the delay costs little. If both truly could not fit, I would
ask their shared manager to choose rather than choose silently.
