"""Who calls whom, for systems whose telemetry does not say.

Metrics alone carry no call graph. These were read on 2026-12-25 from public sources: the
`*_SERVICE_ADDR` settings in the Kubernetes manifests of
github.com/GoogleCloudPlatform/microservices-demo, and the manifests and source code of
github.com/microservices-demo (Sock Shop).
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
SOCK_SHOP = {
    "front-end": ("carts", "catalogue", "orders", "session-db", "user"),
    # The addresses of customer and items arrive with the order.
    "orders": ("carts", "orders-db", "payment", "shipping", "user"),
    "carts": ("carts-db",),
    "catalogue": ("catalogue-db",),
    "user": ("user-db",),
    # Both ends of a queue depend on it.
    "shipping": ("rabbitmq",),
    "queue-master": ("rabbitmq",),
}


def known_calls(services: Collection[str]) -> list[tuple[str, str]]:
    """The calls between these services, or nothing if they are another system."""
    for system in (ONLINE_BOUTIQUE, SOCK_SHOP):
        calls = [(caller, callee) for caller, callees in system.items() for callee in callees]
        if {name for call in calls for name in call} <= set(services):
            return calls
    return []
