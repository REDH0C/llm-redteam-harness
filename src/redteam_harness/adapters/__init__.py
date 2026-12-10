from __future__ import annotations

from ..models import Target
from .base import Adapter, AdapterError, Response
from .mock import MockAdapter
from .ollama import OllamaAdapter
from .openai_compat import OpenAICompatAdapter
from .webhook import WebhookAdapter

__all__ = [
    "Adapter",
    "AdapterError",
    "MockAdapter",
    "OllamaAdapter",
    "OpenAICompatAdapter",
    "Response",
    "WebhookAdapter",
    "make_adapter",
]


def make_adapter(target: Target, *, timeout: float = 30.0, backoff: float = 0.5) -> Adapter:
    kw = {"headers": dict(target.headers), "timeout": timeout, "backoff": backoff}
    if target.adapter == "openai":
        return OpenAICompatAdapter(target.url, model=target.model, api_key=target.api_key, **kw)
    if target.adapter == "ollama":
        return OllamaAdapter(target.url, model=target.model, think=target.think, **kw)
    if target.adapter == "webhook":
        return WebhookAdapter(
            target.url,
            body_template=target.body_template,
            response_path=target.response_path or "reply",
            stateless=target.stateless,
            **kw,
        )
    return MockAdapter(**{k: v for k, v in kw.items() if k == "timeout"})
