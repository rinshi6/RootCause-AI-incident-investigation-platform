"""Structured JSON logging with secret redaction."""

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

_SENSITIVE_PARTS = ("password", "secret", "api_key", "authorization")
REDACTED = "[redacted]"


def redact_secrets(
    _logger: Any, _method: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """Hide top-level fields whose name suggests a secret.

    A safety net only: it cannot see secrets inside messages or nested values.
    """
    for key in event:
        if any(part in key.lower() for part in _SENSITIVE_PARTS):
            event[key] = REDACTED
    return event


def configure_logging(level: str) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_secrets,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
    )
