"""Start the API: `uv run python -m rootcause`."""

import asyncio
import selectors
import sys

import uvicorn

from rootcause.api.app import create_app


def main() -> None:
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=8000))
    if sys.platform == "win32":
        # Async psycopg cannot use the default Windows event loop.
        with asyncio.Runner(
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
        ) as runner:
            runner.run(server.serve())
    else:
        asyncio.run(server.serve())


if __name__ == "__main__":
    main()
