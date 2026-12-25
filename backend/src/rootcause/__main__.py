"""Start the API: `uv run python -m rootcause`."""

import uvicorn

from rootcause.api.app import create_app
from rootcause.core.aio import run


def main() -> None:
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=8000, access_log=False)
    run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
