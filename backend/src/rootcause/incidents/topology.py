"""Who calls whom, for systems whose telemetry does not say.

Metrics alone carry no call graph. This one was read from the `*_SERVICE_ADDR` settings in
the Kubernetes manifests of github.com/GoogleCloudPlatform/microservices-demo (2026-12-25).
"""

from collections.abc import Collection

ONLINE_BOUTIQUE = {
    "frontend": (
        "adservice",
        "cartservice",
        "checkoutservice",
        "currencyservice",
        "productcatalogservice",
        "recommendationservice",
        "shippingservice",
    ),
    "checkoutservice": (
        "cartservice",
        "currencyservice",
        "emailservice",
        "paymentservice",
        "productcatalogservice",
        "shippingservice",
    ),
    "recommendationservice": ("productcatalogservice",),
    "cartservice": ("redis",),
}


def known_calls(services: Collection[str]) -> list[tuple[str, str]]:
    """The calls between these services, or nothing if they are another system."""
    calls = [(caller, callee) for caller, callees in ONLINE_BOUTIQUE.items() for callee in callees]
    return calls if {name for call in calls for name in call} <= set(services) else []
