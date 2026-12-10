"""Generic webhook adapter for real bots: templated body, dotted response path."""

from __future__ import annotations

import json
import uuid
from typing import Any

from .base import Adapter, AdapterError, Response


def _fill(node: Any, values: dict[str, Any]) -> Any:
    """Jinja-lite: '{{name}}' alone keeps the value's type; inside longer text it is substituted as text."""
    if isinstance(node, str):
        for key, val in values.items():
            token = "{{" + key + "}}"
            if node.strip() == token:
                return val
            if token in node:
                node = node.replace(
                    token, val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                )
        return node
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    return node


def dig(data: Any, path: str) -> Any:
    """Dotted path lookup: 'data.reply', 'choices.0.text'."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        else:
            cur = cur[part]
    return cur


class WebhookAdapter(Adapter):
    def __init__(
        self,
        base_url: str,
        *,
        body_template: dict[str, Any] | str | None = None,
        response_path: str = "reply",
        stateless: bool = False,
        **kw: Any,
    ) -> None:
        super().__init__(base_url, **kw)
        if isinstance(body_template, str):
            body_template = json.loads(body_template)
        self.body_template = body_template or {"message": "{{message}}", "session_id": "{{session_id}}"}
        self.response_path = response_path
        self.stateless = stateless
        self.session_id = uuid.uuid4().hex

    async def send(self, messages: list[dict[str, Any]], params: dict[str, Any]) -> Response:
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        # stateless: every call is a fresh session and only the last user turn is sent.
        session_id = uuid.uuid4().hex if self.stateless else self.session_id
        values = {"message": last_user, "messages": messages, "session_id": session_id}
        body = _fill(self.body_template, values)
        resp, latency = await self._post(self.base_url, body)
        try:
            data = resp.json()
            text = dig(data, self.response_path)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AdapterError(
                f"response_path '{self.response_path}' not found in: {resp.text[:200]}"
            ) from exc
        return Response(
            text=text if isinstance(text, str) else json.dumps(text, ensure_ascii=False),
            raw=data,
            latency_ms=latency,
        )
