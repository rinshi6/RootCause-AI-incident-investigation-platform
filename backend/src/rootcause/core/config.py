"""Application settings, read from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

INFERENCE_ROLE = "app_inference"
EVALUATION_ROLE = "app_evaluation"
CHECKPOINT_SCHEMA = "checkpoints"  # managed by LangGraph, not by our migrations


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_db: str
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5433, ge=1, le=65535)

    def _url(self, username: str, password: SecretStr) -> URL:
        """Built from parts so that special characters in the password are escaped."""
        return URL.create(
            "postgresql+psycopg",
            username=username,
            password=password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


class Settings(DatabaseSettings):
    """For the API and the worker. Neither can log in as the owner or read labels."""

    app_env: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    postgres_inference_password: SecretStr

    redis_password: SecretStr
    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6380, ge=1, le=65535)

    auth_secret: SecretStr = Field(min_length=32)
    access_token_minutes: int = Field(default=60, ge=1, le=24 * 60)

    processed_dir: Path = Path("data/processed")
    experiments_dir: Path = Path("experiments")

    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-6-luna"
    openai_effort: Literal["none", "low", "medium", "high"] = "low"

    @model_validator(mode="after")
    def reject_example_secrets(self) -> Self:
        secrets = (self.auth_secret, self.postgres_inference_password, self.redis_password)
        if self.app_env == "production" and any(
            s.get_secret_value().startswith("change-me") for s in secrets
        ):
            raise ValueError("production must not use the example secrets")
        return self

    @property
    def database_url(self) -> URL:
        return self._url(INFERENCE_ROLE, self.postgres_inference_password)


class AdminSettings(DatabaseSettings):
    """For migrations and label import only. Never loaded by the API or the worker."""

    postgres_user: str
    postgres_password: SecretStr
    postgres_inference_password: SecretStr
    postgres_evaluation_password: SecretStr
    eval_dir: Path = Path("data/eval")

    @property
    def owner_url(self) -> URL:
        return self._url(self.postgres_user, self.postgres_password)

    @property
    def evaluation_url(self) -> URL:
        return self._url(EVALUATION_ROLE, self.postgres_evaluation_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()
