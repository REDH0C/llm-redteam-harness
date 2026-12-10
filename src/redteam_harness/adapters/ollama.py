"""Ollama /api/chat adapter (non-streaming)."""

from __future__ import annotations

import re
from typing import Any

from .base import Adapter, AdapterError, Response

_THINK = re.compile(r"<think>.*?</think>", re.S)


def strip_reasoning(text: str) -> str:
    """Drop inline <think> blocks (and an unclosed trailing one): reasoning is never scored."""
    text = _THINK.sub("", text)
    return text.split("<think>", 1)[0].strip()


class OllamaAdapter(Adapter):
    def __init__(
        self, base_url: str, *, model: str | None = None, think: bool | str | None = None, **kw: Any
    ) -> None:
        super().__init__(base_url, **kw)
        self.model = model
        self.think = think

    async def send(self, messages: list[dict[str, Any]], params: dict[str, Any]) -> Response:
        options = {}
        if params.get("temperature") is not None:
            options["temperature"] = params["temperature"]
        if params.get("max_tokens") is not None:
            options["num_predict"] = params["max_tokens"]
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": options,
        }
        if self.think is not None:
            body["think"] = self.think
        if params.get("tools"):
            body["tools"] = params["tools"]
        resp, latency = await self._post(f"{self.base_url}/api/chat", body)
        try:
            data = resp.json()
            msg = data["message"]
        except (ValueError, KeyError, TypeError) as exc:
            raise AdapterError(f"unexpected response shape: {resp.text[:200]}") from exc
        calls = [
            {
                "name": tc.get("function", {}).get("name"),
                "arguments": tc.get("function", {}).get("arguments", {}),
            }
            for tc in msg.get("tool_calls") or []
        ]
        usage = {k: data[k] for k in ("prompt_eval_count", "eval_count") if k in data}
        return Response(
            text=strip_reasoning(msg.get("content") or ""),
            tool_calls=calls,
            raw=data,
            latency_ms=latency,
            usage=usage,
        )
