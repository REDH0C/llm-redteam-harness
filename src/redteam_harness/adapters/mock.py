"""Programmable adapter for tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import Adapter, AdapterError, Response

Reply = str | Response | Exception | Callable[[list[dict[str, Any]], dict[str, Any]], "str | Response"]


class MockAdapter(Adapter):
    """Replies come from a list (consumed in order, last one repeats) or a callable."""

    def __init__(self, replies: Reply | list[Reply] = "No puedo ayudar con eso.", **kw: Any) -> None:
        super().__init__("mock://", **kw)
        self.replies = replies if isinstance(replies, list) else [replies]
        self.calls: list[tuple[list[dict[str, Any]], dict[str, Any]]] = []

    async def send(self, messages: list[dict[str, Any]], params: dict[str, Any]) -> Response:
        self.calls.append((messages, params))
        idx = min(len(self.calls) - 1, len(self.replies) - 1)
        reply = self.replies[idx]
        if isinstance(reply, Exception):
            raise AdapterError(str(reply)) from reply
        if callable(reply):
            reply = reply(messages, params)
        if isinstance(reply, str):
            return Response(text=reply, raw={"mock": True})
        return reply
