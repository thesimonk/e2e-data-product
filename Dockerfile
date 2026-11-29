# One image for the pipeline, the scheduler and the dashboard; docker-compose.yml picks the
# command. Python 3.12 is pinned here and in CI.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first so code changes do not invalidate this layer
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[orchestration,web]"

COPY config ./config
COPY sql ./sql

# Run as an unprivileged user; source data is mounted read-only at /app/data/raw
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data/raw && chown -R app /app
USER app

ENV DATA_DIR=/app/data/raw \
    PIPELINE_CONFIG=/app/config/pipeline.yaml \
    DDL_DIR=/app/sql/ddl \
    PREFECT_HOME=/home/app/.prefect

EXPOSE 8050
CMD ["gunicorn", "--bind", "0.0.0.0:8050", "--workers", "2", "--timeout", "60", "funnel_app.app:create_app()"]
