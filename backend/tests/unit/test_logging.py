from rootcause.core.logging import REDACTED, redact_secrets


def test_secret_fields_are_redacted_and_others_kept() -> None:
    event = redact_secrets(None, "info", {"openai_api_key": "sk-1", "DB_Password": "x", "id": 7})
    assert event == {"openai_api_key": REDACTED, "DB_Password": REDACTED, "id": 7}
