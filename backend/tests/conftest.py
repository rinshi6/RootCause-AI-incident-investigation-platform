import asyncio
import os
from collections.abc import Callable

import pytest

from rootcause.core.aio import new_event_loop

# Wins over the .env file, also in processes that tests start. No test can spend money.
os.environ["OPENAI_API_KEY"] = "not-a-real-key"


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    """Use the same event loop as the application."""
    return {"default": new_event_loop}
