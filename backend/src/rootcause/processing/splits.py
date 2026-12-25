"""Assign cases to splits by (service, fault) pair, never by single case."""

from typing import Literal

Split = Literal["development", "validation", "test"]

_SERVICES = (
    "adservice",
    "cartservice",
    "checkoutservice",
    "currencyservice",
    "productcatalogservice",
)
_FAULTS = ("cpu", "delay", "disk", "loss", "mem")


def split_for(service: str, fault: str) -> Split:
    """Latin square: every service and every fault is equally frequent in each split."""
    diagonal = (_SERVICES.index(service) + _FAULTS.index(fault)) % 5
    if diagonal <= 1:
        return "development"
    return "validation" if diagonal == 2 else "test"
