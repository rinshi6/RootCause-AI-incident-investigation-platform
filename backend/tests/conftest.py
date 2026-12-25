import asyncio
from collections.abc import Callable

import pytest

from rootcause.core.aio import new_event_loop


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    """Use the same event loop as the application."""
    return {"default": new_event_loop}
