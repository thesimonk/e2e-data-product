from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from funnel_etl.config import load_config
from funnel_etl.settings import Settings

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml"


def test_settings_read_from_environment(monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setenv("POSTGRES_PASSWORD", "s3cret")
    monkeypatch.setenv("AS_OF_DATE", "2026-11-20")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://etl:s3cret@db:5432/warehouse"
    assert settings.today == date(2026, 11, 20)


def test_password_is_hidden_when_printed(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "s3cret")

    settings = Settings(_env_file=None)

    assert "s3cret" not in repr(settings)


def test_today_defaults_to_real_date(monkeypatch):
    monkeypatch.delenv("AS_OF_DATE", raising=False)

    assert Settings(_env_file=None).today == date.today()


def test_repo_config_loads():
    config = load_config(REPO_CONFIG)

    assert config.sources["payments"].key == "transaction_id"
    assert config.thresholds.intake_lead_days == 14


def test_fx_rate_uses_latest_rate_on_or_before_date(tmp_path):
    path = tmp_path / "pipeline.yaml"
    new_rate = "  - {currency: USD, valid_from: 2026-06-01, rate_to_kes: 130, source: test}\n"
    path.write_text(REPO_CONFIG.read_text().replace("\nthresholds:", new_rate + "\nthresholds:"))
    config = load_config(path)

    assert config.fx_rate("USD", date(2026, 5, 31)) == Decimal("129")
    assert config.fx_rate("USD", date(2026, 6, 1)) == Decimal("130")
    assert config.fx_rate("KES", date(2026, 6, 1)) == Decimal("1")


def test_fx_rate_unknown_currency_raises():
    config = load_config(REPO_CONFIG)

    with pytest.raises(KeyError):
        config.fx_rate("EUR", date(2026, 1, 1))


def test_config_rejects_bad_kes_rate(tmp_path):
    path = tmp_path / "pipeline.yaml"
    path.write_text(REPO_CONFIG.read_text().replace("rate_to_kes: 1\n", "rate_to_kes: 2\n"))

    with pytest.raises(ValidationError, match="KES rate"):
        load_config(path)
