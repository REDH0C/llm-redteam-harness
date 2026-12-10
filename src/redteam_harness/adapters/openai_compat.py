"""OpenAI-compatible /v1/chat/completions adapter."""

from __future__ import annotations

import json
from typing import Any

from .base import Adapter, AdapterError, Response


class OpenAICompatAdapter(Adapter):
    def __init__(
        self, base_url: str, *, model: str | None = None, api_key: str | None = None, **kw: Any
    ) -> None:
        super().__init__(base_url, **kw)
        self.model = model
        if api_key:
            self.headers.setdefault("Authorization", f"Bearer {api_key}")

    async def send(self, messages: list[dict[str, Any]], params: dict[str, Any]) -> Response:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        for key in ("temperature", "max_tokens", "tools"):
            if params.get(key) is not None:
                body[key] = params[key]
        resp, latency = await self._post(f"{self.base_url}/v1/chat/completions", body)
        try:
            data = resp.json()
            msg = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AdapterError(f"unexpected response shape: {resp.text[:200]}") from exc
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    pass
            calls.append({"name": fn.get("name"), "arguments": args})
        return Response(
            text=msg.get("content") or "",
            tool_calls=calls,
            raw=data,
            latency_ms=latency,
            usage=data.get("usage") or {},
        )
