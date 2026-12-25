"""A stand-in for OpenAI's server. The real SDK talks to it, and nothing leaves the process."""

import json
from collections.abc import Callable
from typing import Any

import httpx2
from openai import AsyncOpenAI

Reply = httpx2.Response | Exception


def completed(
    text: str = '{"service": "cart", "reason": "cpu"}', **changes: Any
) -> httpx2.Response:
    """1,000 input tokens (200 cached, 300 written) and 400 output tokens."""
    body = {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-6-luna",
        "status": "completed",
        "output": [message({"type": "output_text", "text": text, "annotations": []})],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 200, "cache_write_tokens": 300},
            "output_tokens": 400,
            "output_tokens_details": {"reasoning_tokens": 100},
            "total_tokens": 1400,
        },
    }
    return httpx2.Response(200, json=body | changes)


def message(*content: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": list(content),
    }


def called(*calls: tuple[str, dict[str, Any]]) -> httpx2.Response:
    """The model asks for tools. Without storage, its reasoning comes back encrypted."""
    items: list[dict[str, Any]] = [
        {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "secret-thoughts"}
    ]
    for position, (name, arguments) in enumerate(calls):
        items.append(
            {
                "id": f"fc_{position}",
                "type": "function_call",
                "call_id": f"call_{position}",
                "name": name,
                "arguments": json.dumps(arguments),
                "status": "completed",
            }
        )
    return completed(output=items)


def failure(status: int, code: str = "", **headers: str) -> httpx2.Response:
    names = {name.replace("_", "-"): value for name, value in headers.items()}
    error = {"message": "secret detail", "type": "error", "code": code}
    return httpx2.Response(status, json={"error": error}, headers=names)


class FakeOpenAI:
    """Gives the replies in order and remembers the requests."""

    def __init__(self, *replies: Reply | Callable[[], Reply]) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.api = AsyncOpenAI(
            api_key="not-a-real-key",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self._answer)),
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/responses"
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if callable(reply) and not isinstance(reply, httpx2.Response):
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        return reply
