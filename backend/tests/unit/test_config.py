import pytest
from pydantic import ValidationError

from rootcause.core.config import Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "postgres_user": "u",
        "postgres_password": "p@ss/word",
        "postgres_db": "d",
        "redis_password": "r",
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
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    with pytest.raises(ValidationError, match="postgres_password"):
        Settings(_env_file=None, postgres_user="u", postgres_db="d", redis_password="r")
