"""Runtime settings from environment variables (and an optional .env file).

Connection details and secrets live here, never in code or in Git.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "warehouse"
    postgres_user: str = "etl"
    postgres_password: SecretStr = SecretStr("")

    data_dir: Path = Path("data/raw")
    pipeline_config: Path = Path("config/pipeline.yaml")
    ddl_dir: Path = Path("sql/ddl")
    as_of_date: date | None = None
    log_level: str = "INFO"

    slack_webhook_url: SecretStr | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    alert_email_to: str | None = None

    # dashboard
    app_port: int = 8050
    flask_secret_key: SecretStr = SecretStr("")
    # "local": users below log in with a password. "header": trust identity headers set by a
    # single sign-on proxy in front of the app (see funnel_app/auth.py).
    auth_mode: str = "local"
    # Local users as "username:role:password" separated by commas; roles are admissions,
    # marketing, finance and admin. Only finance and admin see revenue.
    app_users: SecretStr = SecretStr("")
    cache_timeout_seconds: int = 3600

    # Secret for keyed pseudonymisation (HMAC) of people. Lives only in the environment, never
    # in the database, so database access alone cannot link a token back to a person.
    pseudonym_key: SecretStr = SecretStr("")

    @property
    def database_url(self) -> str:
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def today(self) -> date:
        """Business 'today': AS_OF_DATE when set, otherwise the real date."""
        return self.as_of_date or date.today()
