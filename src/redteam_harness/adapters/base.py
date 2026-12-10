"""Adapter interface and shared HTTP retry logic."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}


class AdapterError(Exception):
    """The target could not be reached or kept failing after retries."""


@dataclass
class Response:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw: Any = None
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)


class Adapter(ABC):
    def __init__(
        self,
        base_url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = headers or {}
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff

    @abstractmethod
    async def send(self, messages: list[dict[str, Any]], params: dict[str, Any]) -> Response: ...

    async def _post(self, url: str, payload: dict[str, Any]) -> tuple[httpx.Response, float]:
        """POST with exponential backoff on 429/5xx and network errors. Returns (response, latency_ms)."""
        last: str = ""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(self.retries + 1):
                start = time.perf_counter()
                try:
                    resp = await client.post(url, json=payload, headers=self.headers)
                except httpx.HTTPError as exc:
                    last = f"{type(exc).__name__}: {exc}"
                else:
                    latency = (time.perf_counter() - start) * 1000
                    if resp.status_code not in RETRY_STATUS:
                        if resp.status_code >= 400:
                            raise AdapterError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                        return resp, latency
                    last = f"HTTP {resp.status_code}"
                if attempt < self.retries:
                    await asyncio.sleep(self.backoff * 2**attempt)
        raise AdapterError(f"{url} failed after {self.retries + 1} attempts ({last})")
