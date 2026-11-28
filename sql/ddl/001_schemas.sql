-- Warehouse layers. Data only moves forward: raw -> staging -> dw.
-- Each layer is rebuilt or merged from the one before it; nothing is transformed in place.

-- raw: source extracts exactly as delivered (every column as text) plus load metadata.
--      Append-only. Lets any run be replayed and any number traced back to a file and row.
CREATE SCHEMA IF NOT EXISTS raw;

-- staging: typed and cleaned rows, one table per source, ready to load into the star schema.
CREATE SCHEMA IF NOT EXISTS staging;

-- dw: the star schema (dimensions and facts) that queries and the dashboard read.
CREATE SCHEMA IF NOT EXISTS dw;

-- ops: pipeline run log, data-quality results and the rejects (quarantine) table.
CREATE SCHEMA IF NOT EXISTS ops;

COMMENT ON SCHEMA raw IS 'Source extracts as delivered, all text, append-only, with load metadata';
COMMENT ON SCHEMA staging IS 'Typed and cleaned source rows, input to the star schema';
COMMENT ON SCHEMA dw IS 'Star schema: conformed dimensions and fact tables';
COMMENT ON SCHEMA ops IS 'Pipeline runs, data-quality results and rejected rows';
