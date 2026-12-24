import asyncio
import selectors
import sys
from collections.abc import Callable

import pytest


def _selector_loop() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop(selectors.SelectSelector())


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    """Async psycopg cannot use the default Windows event loop."""
    if sys.platform == "win32":
        return {"selector": _selector_loop}
    return {"default": asyncio.new_event_loop}
