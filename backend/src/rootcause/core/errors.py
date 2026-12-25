"""Errors with a meaning for the caller. The API turns them into problem details."""


class DomainError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(DomainError):
    status = 404
    code = "not_found"


class ConflictError(DomainError):
    status = 409
    code = "conflict"


class UnauthenticatedError(DomainError):
    status = 401
    code = "unauthenticated"


class ForbiddenError(DomainError):
    status = 403
    code = "forbidden"


class RateLimitedError(DomainError):
    status = 429
    code = "rate_limited"

    def __init__(self, detail: str, retry_after_s: int) -> None:
        super().__init__(detail)
        self.retry_after_s = retry_after_s


class TelemetryError(DomainError):
    """The telemetry file is missing or is not the one that was imported."""

    status = 503
    code = "telemetry_unavailable"
