"""Why a model call produced no usable answer. No message contains prompt or model text."""

from rootcause.core.errors import DomainError


class ModelError(DomainError):
    """The caller can continue without the model."""


class BudgetExceededError(ModelError):
    """The call was not made, because it might have cost more than is left."""

    status = 409
    code = "budget_exceeded"


class ModelNotConfiguredError(ModelError):
    status = 503
    code = "model_not_configured"


class ModelUnavailableError(ModelError):
    """Overload, rate limits or network trouble. A later call may work."""

    status = 503
    code = "model_unavailable"


class ModelRejectedError(ModelError):
    """A wrong key, an empty account or an invalid request. Repeating does not help."""

    status = 502
    code = "model_rejected"


class ModelRefusedError(ModelError):
    status = 502
    code = "model_refused"


class ModelOutputError(ModelError):
    """The answer was cut off or does not match its schema."""

    status = 502
    code = "model_output_invalid"
