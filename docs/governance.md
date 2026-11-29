# Governance and privacy

The extracts hold personal data: names, emails, phone numbers, application decisions and
payments. This note explains how the design protects it. Section references are to the Kenya
Data Protection Act, 2019 (the Act) as I understand it; they should be confirmed with a
qualified data protection adviser before being relied on.

## 1. Which principles apply and how the design reflects them

The Act's principles (section 25) require personal data to be processed lawfully, fairly and
transparently; collected for explicit, specified purposes; adequate, relevant and limited to what
is needed; accurate; kept no longer than necessary; and protected by appropriate security. Section
41 adds data protection by design and by default, and the Office of the Data Protection
Commissioner (ODPC) expects controllers to be registered and to report breaches promptly.

| Principle | In this design |
| --- | --- |
| **Minimisation** | Only contact fields needed to identify a person are kept (email, phone, name). Everything the dashboard shows is aggregated; analysts work from pseudonymous tokens (section 2), never contact details. Logs record row counts, never row contents. |
| **Purpose limitation** | The warehouse exists for admissions and revenue reporting. Contact details sit in one table, `dw.dim_person`, which no reporting role can read, so they cannot quietly be reused for, say, marketing lists. |
| **Accuracy** | Cleaning rules normalise emails and phones; data-quality checks and the rejects table make errors visible instead of silently loading them. |
| **Retention** | Proposed: raw extracts kept 24 months for re-processing and audit, then deleted; people with no application after 24 months anonymised (token and contacts removed, counts kept); payment records kept as long as tax law requires, without contact details beyond that. A scheduled job would enforce this. |
| **Access control** | Database roles (`analyst`, `finance_analyst`, `data_protection_officer`) and dashboard roles; least privilege by default. Re-identification is a logged, separate privilege. |
| **Security** | Secrets only in environment variables or a secret manager; no personal data in Git (the repo data is synthetic); TLS and SSO in production (section 3). |

## 2. Pseudonymising contact details for analysts

**Technique: keyed pseudonymisation with HMAC-SHA256.** The pipeline computes
`person_token = HMAC-SHA256(secret_key, identity_key)` for each person
([`identity.py`](../src/funnel_etl/identity.py)). The key comes from the `PSEUDONYM_KEY`
environment variable and never enters the database.

**Why not a plain hash:** emails and phone numbers are guessable. Anyone could hash a list of
known emails (or all 10^9 Kenyan mobile numbers) and match the results. With HMAC, that attack
also needs the secret key, which analysts and database administrators do not have.

Analysts query the `analyst` schema and the marts ([`008_access.sql`](../sql/ddl/008_access.sql)):

```sql
-- what an analyst sees: a token instead of the person
CREATE VIEW analyst.leads AS
SELECT l.lead_id, p.person_token, pr.program_name, ch.channel_name, i.intake_code,
       d.full_date AS created_date
FROM dw.fct_lead l
JOIN dw.dim_person p USING (person_key) ...;
GRANT SELECT ON analyst.leads TO analyst;   -- no grant on dw.dim_person
```

Funnel, marketing and (for finance) revenue numbers all come from these views and the marts.
Counting distinct `person_token`s gives exactly the same results as counting people.

**Trade-offs.**
- *De-duplication has to happen before tokenising.* The token is built from the normalised
  identity (email, or phone when there is no email), so exact duplicates still collapse to one
  token. But analysts cannot spot near-duplicates (a typo in an email) from tokens; that matching
  stays in the pipeline, which sees the real values.
- *The key is critical.* Losing it means new tokens no longer match old ones; leaking it weakens
  the protection to that of a plain hash. It belongs in a secret manager with rotation, and
  rotating means re-tokenising everyone in one run.
- Small groups can still identify someone (for example one Cybersecurity student from a small
  town). Published breakdowns should hide counts under 5.

**Re-identification by an authorised person, with a log.** Only the
`data_protection_officer` role can call `ops.reidentify(token, reason)`. The function writes who
asked, when and why to `ops.reidentification_log` in the same transaction as the lookup, so there
is no lookup without a log row, and a reason of at least 10 characters is required:

```sql
SELECT * FROM ops.reidentify('3f9a...e1', 'Erasure request ER-2026-014');
```

## 3. Who sees finance data and how it is enforced

**Who:** the finance team and the dashboard administrator. Admissions and marketing staff see
counts of paying students but not amounts, fees or balances.

**In the database:** payments and fee data (`analyst.payments`, `mart.application_outcome`,
`mart.payment_daily`) are granted only to `finance_analyst`. The `analyst` role gets a
"permission denied" error on them; tests check this on every build. Contact details are not
granted to either role.

**In the app:** each user has a role ([`auth.py`](../src/funnel_app/auth.py)). The Revenue tab is
only built for `finance` and `admin`, and the server checks the role again before rendering a
view, so calling the API directly does not get around it. With single sign-on (`AUTH_MODE=header`
behind a proxy such as oauth2-proxy or Google IAP), the role comes from the user's group in the
identity provider (`bi-finance`), so access follows HR changes automatically.

**Next step:** the dashboard currently uses one database login for all users. In production it
should connect with a non-finance login for non-finance users, so the database enforces the rule
even if the app had a bug.

## 4. A data-quality incident that has reached leadership

**Detect.** Most issues are caught before they reach anyone: critical checks roll a load back
and alert ([`quality.py`](../src/funnel_etl/quality.py)). The ones that get through are
plausible-looking numbers that are wrong. These are caught by reconciliation (net revenue per
intake against Finance's ledger each month), by week-on-week change checks (for example "leads
moved more than 30%"), or by a user noticing.

**First three actions.**
1. **Contain and tell people.** Put a "numbers under review" note on the affected view and
   message the people who use it, saying which figures are affected and since when. Leadership
   should hear it from the data team first.
2. **Find the cause and the extent.** Every number traces back to a run
   (`ops.pipeline_run`), a file (`ops.source_file`) and a row (`raw.*`). Compare the bad load
   with the last good one to find the rule, file or code change responsible.
3. **Restore correct numbers.** Re-run the pipeline at the last good version, or with the fix,
   from the raw files (which are never changed), then confirm against the reconciliation and
   remove the note.

**Stop it recurring.** Write a blameless review. Add the case to the test fixture so a test fails
if it comes back, and add or tighten a check (for example make a warning critical).

## 5. Erasure request: "Please delete everything you hold about me"

**Where to search.** Normalise their email (lower-case, `+tag` removed) and phone with the
pipeline's own functions and find their `identity_key` in `dw.dim_person`. The identity rules link
every lead, application and payment, including rows without email (matched by phone or
`lead_id`). Search `raw.*`, `staging.*` and `ops.rejects` the same way. The dashboard cache holds
only aggregates and logs hold no row contents. Backups cannot be edited.

**Delete, anonymise or keep.** Delete leads, contact details, names and raw rows. Unlink
applications from the person so funnel counts stay correct. **Keep payment records** (amount,
date, transaction id) because tax law requires Finance to retain them, but detach them from
contact details, and record that legal obligation as the reason.

**Stop it reloading.** Add the person's HMAC token to a suppression list. The transform drops
incoming rows whose normalised email or phone produces that token, counting them but storing
nothing. Ask the source system owners to delete too.

**Prove it.** Record the request id, date, token, operator and rows removed per table, plus a
repeat search returning nothing. Then send the confirmation and delete the request email.
Backups expire under the retention policy; the suppression list is re-applied after any restore.
