# Query performance at 1 million rows

## Setup

- **Data:** the delivered extracts, loaded by the pipeline, then copied 49 times with new ids by
  [`sql/perf/generate_volume.sql`](../sql/perf/generate_volume.sql). Dates, programs, channels,
  statuses and amounts are kept, so the data has the same shape as the real thing.

  | Table | Rows | Size |
  | --- | ---: | ---: |
  | `fct_lead` (largest fact) | 1,000,000 | 191 MB |
  | `fct_payment` | 426,300 | 96 MB |
  | `fct_application` | 300,000 | 61 MB |
  | `dim_person` | 932,000 | |

- **Server:** PostgreSQL 16.16 in Docker on a laptop, default settings (`work_mem` 4 MB).
- **Method:** each query run 3 times through `psql` with output discarded; the median is shown.
  `EXPLAIN (ANALYZE, BUFFERS)` was used to read plans, but not for timing: its per-row
  instrumentation inflated Q5 from 3.9 s to 15.8 s.
- **Reproduce:** see [Reproducing](#reproducing) below.

## Baseline

| Query | Median |
| --- | ---: |
| Q1 funnel by intake and program | 2,485 ms |
| **Q2 cost per lead and per enrolled student** | **4,046 ms** |
| Q3 revenue versus expected fees | 2,102 ms |
| Q4 time to convert | 2,159 ms |
| Q5 duplicate leads | 3,736 ms |

Q2 is the slowest, with Q5 close behind. Q2 was tuned with a materialised view, because a
dashboard view runs it on every page load. Q5 was also tuned (see [Q5](#q5-rewrite-without-a-new-index)).

## Q2: before

Full plan: [`perf/q2_before.txt`](perf/q2_before.txt). Execution time 4,708 ms. Where the time goes:

```
Merge Left Join                                  (actual time=4403..4575 rows=60)
  -> Merge Left Join  leads per channel and month (actual time=1530..1697)
       -> GroupAggregate
            -> Sort  (rows=549,751)  Sort Method: external merge  Disk: 33320kB
                 -> Hash Join -> Seq Scan on fct_lead (rows=1,000,000)
  -> Finalize GroupAggregate  enrolled per channel and month (actual time=2874..2878)
       -> Gather Merge  (3 processes, each repeating the work below)
            -> GroupAggregate  net paid per application  (733 ms, 426,300 payments)
            -> Unique  first lead per person               (1,123 ms, 1,000,000 leads)
Buffers: shared hit=4,458,573 read=41,664, temp read=9,534 written=11,250
Execution Time: 4707.988 ms
```

Two aggregations dominate: counting distinct people per channel and month sorts 550k joined lead
rows and spills 33 MB to disk (about 1.7 s), and crediting enrolled students to a channel finds every person's first
lead (1M rows) and every application's net payments (426k rows), repeated in each of three
parallel processes (about 2.9 s).

## Q2: after

Query: [`sql/queries/q2_cost_per_lead_and_enrolled_mart.sql`](../sql/queries/q2_cost_per_lead_and_enrolled_mart.sql).
Full plan: [`perf/q2_after.txt`](perf/q2_after.txt).

```
Subquery Scan on rolling              (actual time=0.275..0.774 rows=60)
  -> WindowAgg
       -> Sort  Sort Method: quicksort  Memory: 28kB
            -> Seq Scan on channel_month  (rows=60)
Buffers: shared hit=7
Execution Time: 0.908 ms
```

**4,046 ms to 7.7 ms** end to end (0.9 ms of execution). It returns exactly the same 60 rows
as the original on the 1M-row data, and a test checks the two match on every run.

## Why a materialised view

The work is aggregation over a million rows, and an index cannot remove that: covering indexes
on `fct_lead (channel_key, created_date_key, person_key)` and `(person_key, created_date_key)`
only took Q2 from 6.0 s to 4.8 s. Partitioning `fct_lead` by month would not help either: Q2
reads every month, so there is nothing to prune. The answer only changes when the pipeline
loads new data (weekly), so computing it once per load and reading 60 pre-computed rows is the
right shape. `mart.application_outcome` (one row per application with channel, net paid and
first payment date) is shared by Q2's view and by the dashboard's funnel and revenue views.

## Trade-offs

| | |
| --- | --- |
| **Write cost** | Refreshing all five marts takes about 15 s per pipeline run at 1M leads: 9.5 s for `application_outcome`, under 2.5 s for each of the others (under 1 s in total on the real 20k). The pipeline run gets that much longer; nothing else slows down. |
| **Storage** | `mart.application_outcome` 50 MB, the other four marts under 2 MB together: about a quarter of `fct_lead`'s 191 MB. |
| **Refresh strategy** | `REFRESH MATERIALIZED VIEW CONCURRENTLY` at the end of every pipeline run, inside the run's transaction and only after the data-quality checks pass. A failed run leaves the views on the last good load. `CONCURRENTLY` (enabled by a unique index on each view) means dashboard reads are never blocked during the refresh. |
| **Staleness** | The views are exactly as fresh as the warehouse: they change in the same commit as the load. With the weekly schedule, numbers can be up to a week old, which is the same as before. If a source ever arrived more often, the refresh would simply run with it. |

## Q5: rewrite without a new index

Q5 sorted all 1M leads by email to rank duplicates, spilling about 66 MB to disk. Two changes,
same rows returned (checked on the 1M-row data):

1. Keep only people with more than one lead before ranking (a cheap `GROUP BY person_key`), so
   the window functions sort about 150k rows instead of 1M.
2. Partition by `person_key` instead of the email text. Every normalised email belongs to
   exactly one person, so the result is the same and integer comparisons are cheaper.

**3,736 ms to 1,474 ms.** An index on `fct_lead (person_key, updated_at DESC, lead_id DESC)` was
also tried. The planner used it (index-only scan, no sort for the window), but the time did not
change (1.35 to 1.43 s), because the remaining cost is the final sort by email for output. It
was not added: on the largest table it would slow every load and use space for no gain.

## Dashboard views at 1M rows

Every view must render in under 2 seconds. Measured with `python scripts/perf.py dashboard`,
which renders each view through the real app with an empty cache (the first, slowest load):

| View | No filters | One intake and program | Date range (4 months) |
| --- | ---: | ---: | ---: |
| Admissions funnel | 364 ms | 130 ms | 159 ms |
| Marketing efficiency | 86 ms | 73 ms | 84 ms |
| Revenue | 134 ms | 71 ms | 145 ms |
| Time to convert | 696 ms | 97 ms | 271 ms |
| Data quality | 19 ms | 11 ms | 11 ms |

Later loads with the same filters come from the cache (milliseconds) until the next pipeline
run, whose id is part of every cache key.

What it took:
- **All views read marts, not facts.** `mart.payment_daily` and `mart.channel_month_program`
  join the views listed above; together they are under 1 MB.
- **The funnel's lead counts are pre-aggregated.** The first version counted distinct people
  live from a 920k-row person table: 3.1 s unfiltered. Raising `work_mem` and hashing instead
  of sorting only reached about 1.8 s. The fix was the definition: a lead is a person interested
  in an intake and program (as in Q1), so totals are sums of rows. That made
  `mart.lead_funnel_daily` possible (9,259 rows at 1M leads) and the funnel takes 364 ms. On
  the real data, 903 people are interested in two intakes, so the total is 19,311 leads against
  18,400 distinct people; the user guide says so.
- **Dashboard connections get `work_mem=64MB`** (connection option, not a server setting), so
  the percentiles in the time-to-convert view sort in memory.

## Reproducing

```bash
make test-db                                 # PostgreSQL on port 55432
export POSTGRES_HOST=localhost POSTGRES_PORT=55432 POSTGRES_USER=postgres \
       POSTGRES_PASSWORD=test POSTGRES_DB=perf AS_OF_DATE=2026-11-20
docker exec funnel-test-db psql -U postgres -c 'CREATE DATABASE perf'
funnel-etl init-db && funnel-etl run         # load the delivered data
python scripts/perf.py generate --copies 49  # 1,000,000 leads, about 7 minutes
python scripts/perf.py benchmark             # median timings of every query
python scripts/perf.py explain q2_cost_per_lead_and_enrolled.sql --out docs/perf/q2_before.txt
python scripts/perf.py dashboard             # first render time of every view
```

`scripts/perf.py` refuses to run unless the database name ends in `perf`, so it cannot touch a
real warehouse.
