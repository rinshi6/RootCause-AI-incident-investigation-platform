import pytest
from pydantic import ValidationError

from rootcause.core.config import Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "postgres_db": "d",
        "postgres_inference_password": "p@ss/word",
        "redis_password": "r",
        "auth_secret": "s" * 32,
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def test_password_with_special_characters_is_escaped() -> None:
    url = make_settings().database_url
    assert "p%40ss%2Fword" in url.render_as_string(hide_password=False)


def test_secrets_are_hidden_when_printed() -> None:
    settings = make_settings(openai_api_key="sk-test")
    assert "p@ss/word" not in repr(settings)
    assert "sk-test" not in repr(settings)


def test_missing_password_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_PASSWORD", raising=False)
    with pytest.raises(ValidationError, match="redis_password"):
        Settings(
            _env_file=None, postgres_db="d", postgres_inference_password="p", auth_secret="s" * 32
        )


def test_application_logs_in_as_the_restricted_role() -> None:
    assert make_settings().database_url.username == "app_inference"
    assert "postgres_password" not in Settings.model_fields


def test_production_rejects_example_secrets() -> None:
    with pytest.raises(ValidationError, match="example secrets"):
        make_settings(app_env="production", redis_password="change-me")
