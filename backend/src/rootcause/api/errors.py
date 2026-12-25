"""Every error leaves the API as RFC 9457 problem details."""

from http import HTTPStatus
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from rootcause.core.errors import DomainError, RateLimitedError, UnauthenticatedError

log = structlog.get_logger()


def problem(
    status: int, code: str, detail: str, headers: dict[str, str] | None = None, **extra: Any
) -> JSONResponse:
    body = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "code": code,
        "detail": detail,
        "request_id": structlog.contextvars.get_contextvars().get("request_id"),
    }
    return JSONResponse(body | extra, status, headers, media_type="application/problem+json")


def internal_error(error: Exception) -> JSONResponse:
    """Log the details and return none of them."""
    log.error("unhandled_error", exc_info=error)
    return problem(500, "internal_error", "unexpected error; quote the request ID when reporting")


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain(_request: Request, error: DomainError) -> JSONResponse:
        headers = {}
        if isinstance(error, UnauthenticatedError):
            headers["WWW-Authenticate"] = "Bearer"
        if isinstance(error, RateLimitedError):
            headers["Retry-After"] = str(error.retry_after_s)
        return problem(error.status, error.code, error.detail, headers)

    @app.exception_handler(HTTPException)
    async def http(_request: Request, error: HTTPException) -> JSONResponse:
        code = HTTPStatus(error.status_code).name.lower()
        return problem(error.status_code, code, str(error.detail), dict(error.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def validation(_request: Request, error: RequestValidationError) -> JSONResponse:
        # The rejected input is left out: it could be a password.
        fields = [
            {"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
            for item in error.errors()
        ]
        return problem(422, "invalid_request", "the request is invalid", errors=fields)
