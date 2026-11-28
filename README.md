# Admissions Funnel Data Product

An end-to-end data product for a training academy's admissions funnel and its link to revenue.
It takes four messy source extracts (leads, applications, payments, campaign spend) and two
reference tables, cleans and validates them in a tested Python pipeline, loads a PostgreSQL star
schema, and serves a Flask + Plotly Dash dashboard.

The dashboard answers four questions:

1. How many leads, applications, admissions and paying students are there per intake, program and
   channel, and what is the conversion rate at each step?
2. What is the cost per lead and cost per enrolled student by channel?
3. What is collected revenue versus outstanding fees per intake, in KES?
4. How long does a lead take to move from first contact to application to first payment?

All data in `data/raw/` is synthetic. See [`data/raw/README_data.md`](data/raw/README_data.md).

> Status: in progress. The build plan is tracked in [`TODO.md`](TODO.md).

## Setup and run

Requirements: Python 3.12+, GNU Make, Docker with the Compose plugin.

```bash
git clone https://github.com/thesimonk/e2e-data-product.git
cd e2e-data-product
cp .env.example .env      # then edit the values
make setup                # create .venv and install the package with dev tools
make test                 # run the test suite
```

Run `make help` to list every command. Starting the full stack with Docker Compose is added in TODO 11.2.

## Testing

```bash
make test-db       # start a throwaway PostgreSQL on port 55432 (needs Docker)
make test          # all tests; database tests are skipped if no database is running
make test-db-down  # stop it
make lint          # ruff lint and format checks
```

Integration tests create their own temporary database and drop it afterwards. Point them at a
different server with `TEST_DATABASE_URL`.

## Architecture

_To be written (TODO 13.4)._

## Design decisions

See [`docs/decisions.md`](docs/decisions.md) for each choice, the reasoning and the alternatives
rejected. A summary will be added here (TODO 13.4).

## Data cleaning rules

_To be written (TODO 4.20)._

## Orchestration

_To be written (TODO 8.5)._

## Release and rollback

_To be written (TODO 11.6)._

## Known limitations and next steps

_To be written (TODO 13.5)._

## Use of AI tools

_To be written (TODO 13.6)._

## Repository layout

```
config/          pipeline settings (sources, exchange rates, thresholds)
data/raw/        source extracts as delivered (synthetic)
docs/            design and stakeholder documents
scripts/         one-off tools (data profiling)
sql/ddl/         warehouse DDL, applied in file-name order
src/funnel_etl/  pipeline package
tests/           unit and integration tests
tests/fixtures/  small hand-written extracts with every known data problem
```
