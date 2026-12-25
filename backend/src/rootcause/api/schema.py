"""Print the OpenAPI description: `uv run python -m rootcause.api.schema`.

The dashboard generates its types from the copy in `frontend/openapi.json`.
"""

import json
import sys

from pydantic import SecretStr

from rootcause.api.app import create_app
from rootcause.core.config import Settings


def openapi_json() -> str:
    # Nothing connects to these. The description must not depend on somebody's .env.
    unused = SecretStr("only-needed-to-build-the-application")
    settings = Settings(
        postgres_db="unused",
        postgres_inference_password=unused,
        redis_password=unused,
        auth_secret=unused,
    )
    return json.dumps(create_app(settings).openapi(), indent=1) + "\n"


if __name__ == "__main__":
    # Bytes, because a text stream would use other line ends and encodings on Windows.
    sys.stdout.buffer.write(openapi_json().encode())
