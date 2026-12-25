"""The applications whose telemetry we can read, and which columns every case must have."""

from dataclasses import dataclass


@dataclass(frozen=True)
class System:
    services: tuple[str, ...]
    stores: tuple[str, ...]  # databases and queues, without workload or latency
    external: bool = False  # kept for the final check, so every case is a test case

    @property
    def columns(self) -> tuple[str, ...]:
        """RE1's `error` columns are left out on purpose.

        Which of them exist depends on the fault type (docs/02-dataset-analysis.md, 6.3).
        """
        return tuple(
            f"{service}_{metric}"
            for service in self.services
            for metric in ("cpu", "mem", "workload", "latency")
            if service not in self.stores or metric in ("cpu", "mem")
        )


ONLINE_BOUTIQUE = System(
    services=(
        "adservice",
        "cartservice",
        "checkoutservice",
        "currencyservice",
        "emailservice",
        "frontend",
        "paymentservice",
        "productcatalogservice",
        "recommendationservice",
        "redis",
        "shippingservice",
    ),
    stores=("redis",),
)
# Left out: `rabbitmq-exporter`, which only measures, and a stray `istio-init` column.
SOCK_SHOP = System(
    services=(
        "carts",
        "carts-db",
        "catalogue",
        "catalogue-db",
        "front-end",
        "orders",
        "orders-db",
        "payment",
        "queue-master",
        "rabbitmq",
        "session-db",
        "shipping",
        "user",
        "user-db",
    ),
    stores=("carts-db", "catalogue-db", "orders-db", "rabbitmq", "session-db", "user-db"),
    external=True,
)
SYSTEMS = {"re1-ob": ONLINE_BOUTIQUE, "re1-ss": SOCK_SHOP}
