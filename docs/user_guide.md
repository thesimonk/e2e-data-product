# Admissions dashboard: user guide

The dashboard brings leads, applications, payments and marketing spend into one place, refreshed
automatically every Monday morning. Sign in with the username and password you were given.

## Using it

- **Banner at the top:** when the data was last refreshed. If it says the latest run *failed*,
  the numbers are still correct but from the last successful refresh.
- **Filters** (intake, program, date range) apply to every view and stay set when you switch
  views. Leave a filter empty to include everything.
- **Tabs:** one per view below. Revenue is visible to Finance only.
- Hover over any chart for exact numbers. "No data for these filters" means nothing matches:
  clear a filter or widen the dates.

## The views and what the numbers mean

**Admissions funnel.** How many people move through each step, per intake and program.

| Number | Definition |
| --- | --- |
| Leads | People who enquired about a program, counted in the first intake that starts at least 14 days after their enquiry. Someone with enquiries for two intakes or programs counts in each, so totals are the sum of the rows |
| Applications | Applications for the intake and program |
| Admitted | Applications offered a place: Admitted, Enrolled or Withdrawn |
| Paying students | Applications whose payments minus refunds are above zero |
| Conversion % | Each step divided by the step before it |
| Channel | Where the student came from: the channel of the enquiry linked to their application, or else their first enquiry. "No lead record" means the application has no enquiry on file |

**Marketing efficiency.** What each paid channel costs.

| Number | Definition |
| --- | --- |
| Spend | Campaign spend that month, in KES (US dollars converted at 129 KES) |
| Cost per lead | Spend divided by people who enquired through the channel that month |
| Cost per enrolled student | Spend divided by paying students (payments minus refunds above zero) whose first payment was that month, credited to their channel |
| 3-month rolling | Spend over the month and the two before it, divided by leads (or students) over the same three months; it smooths out quiet months |

Only paid channels (Facebook, Google Ads, Instagram, LinkedIn, TikTok) have spend. The intake
filter does not apply here, because spend is recorded by month. Filtering by program leaves out
brand-awareness spend, which has no program.

**Revenue (Finance only).** Money expected, received and still owed, per intake, in KES.

| Number | Definition |
| --- | --- |
| Expected fees | The full fee for every Enrolled student, at the price when they applied: Software Engineering 200,000 KES before 1 March 2026, Full-Stack Software Engineering 210,000 KES from then |
| Collected | Payments minus refunds. Can exceed expected: students who withdrew may have kept part of their payment with us (grey bars) |
| Outstanding | For each Enrolled student, fee minus what they have paid. Differences under 5 KES are currency rounding and count as paid |
| Collected from enrolled | What Enrolled students have paid as a share of expected |

Refunds always reduce collected revenue; they are never counted as a payment. The date range
changes only the monthly cash chart and "collected in the selected dates"; the intake totals are
always to date.

**Time to convert.** How long people take to move from first enquiry to application to first
payment, per program. The **median** is the middle person: half are faster. The **90th
percentile**: nine in ten are faster. Each step counts everyone who has both dates.

**Data quality.** What the latest refresh checked and which rows it set aside, with the reason.
It shows counts only; the rows themselves contain personal details.

## When a number looks wrong

1. **Check the banner.** A failed refresh means you are seeing the previous week's numbers.
2. **Check the filters.** A forgotten intake or date filter is the most common cause.
3. **Check the definition above.** For example, revenue counts the price when the student
   applied, not today's price, and leads count a person once per intake they are interested in.
4. **Open Data quality.** Rows set aside (duplicates, payments that match no student) are not in
   any number. Known gaps are listed as warnings: 15 campaign-months have no spend recorded, and
   20 applications had an impossible application date and are left out of time-to-convert.
5. **Ask the data team** with the view, the filters and the number. Every figure can be traced
   back to the source file and row.

Numbers on this dashboard come from the same definitions as the reports in `sql/queries/`;
automated tests check that they match.
