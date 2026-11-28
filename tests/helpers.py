"""Shared test helpers."""

from pathlib import Path

from funnel_etl.config import PipelineConfig, load_config

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml"


def fixture_config() -> PipelineConfig:
    """Repo config with freshness and reject-share limits relaxed. Hand-written fixtures are
    old and small, so those two checks would fail on them by design; real deliveries keep the
    strict limits."""
    config = load_config(REPO_CONFIG)
    relaxed = config.thresholds.model_copy(
        update={"freshness_max_days": 10_000, "max_reject_share": 1.0}
    )
    return config.model_copy(update={"thresholds": relaxed})
