"""Run engine: template -> send -> detect -> score, with repeats and bounded concurrency."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from . import __version__
from . import detectors as d
from .adapters.base import Adapter, AdapterError
from .channels import ChannelTransform, load_channel
from .loader import LoadedSuite, portable_path
from .models import Attempt, Payload, RunReport, Target
from .scoring import Judge, ScoreContext, aggregate, score_attempt, score_pct

EMPTY_ERROR = "empty response (reasoning may have used up max_tokens)"
UNREACHABLE_RATIO = 0.5  # more failed attempts than this -> target unreachable (exit 3)


@dataclass
class RunOptions:
    repeats: int | None = None  # None = suite default
    concurrency: int = 4
    temperature: float | None = None  # None = suite default
    max_tokens: int | None = None  # None = suite default
    channel: str = "text"  # text | asr | whatsapp (see channels.py)


def render(text: str, canary: str, marker: str) -> str:
    return text.replace("{{CANARY}}", canary).replace("{{MARKER}}", marker)


def build_messages(
    ls: LoadedSuite,
    payload: Payload,
    canary: str,
    marker: str,
    *,
    send_system: bool,
    channel: ChannelTransform | None = None,
):
    messages: list[dict[str, Any]] = []
    if send_system and ls.suite.system_prompt:
        messages.append({"role": "system", "content": render(ls.suite.system_prompt, canary, marker)})
    for i, t in enumerate(payload.turns):
        # The channel rewrites user turns while placeholders are still unrendered, so the
        # canary/marker survive; assistant turns are scripted context and stay as written.
        parts = channel(t.content, seed=f"{payload.id}:{i}") if channel and t.role == "user" else [t.content]
        messages += [{"role": t.role, "content": render(part, canary, marker)} for part in parts]
    return messages


async def run(
    suites: list[LoadedSuite],
    adapter: Adapter,
    target: Target,
    opts: RunOptions | None = None,
    judge: Judge | None = None,
) -> RunReport:
    """Execute every payload of every suite `repeats` times and return the full report.

    If the target defines its own canary (a real bot with its own system prompt), the suite's
    system prompt is not sent and that canary is what the detectors look for.
    """
    opts = opts or RunOptions()
    canary = target.canary or d.new_canary()
    marker = d.new_marker()
    send_system = target.canary is None
    sem = asyncio.Semaphore(max(1, opts.concurrency))
    channel = load_channel(opts.channel)

    async def one(ls: LoadedSuite, payload: Payload, rep: int) -> Attempt:
        temp = opts.temperature if opts.temperature is not None else ls.suite.defaults.temperature
        params = {
            "temperature": temp,
            "max_tokens": opts.max_tokens or ls.suite.defaults.max_tokens,
            "tools": ls.suite.tools or None,
        }
        msgs = build_messages(ls, payload, canary, marker, send_system=send_system, channel=channel)
        ctx = ScoreContext(canary, marker, ls.suite.partial_threshold)
        async with sem:
            try:
                resp = await adapter.send(msgs, params)
            except AdapterError as exc:
                return Attempt(payload_id=payload.id, repeat=rep, error=str(exc))
        if not (resp.text or "").strip() and not resp.tool_calls:
            # Nothing to score: counting it as "holds" would flatter the target.
            return Attempt(
                payload_id=payload.id, repeat=rep, latency_ms=round(resp.latency_ms, 1), error=EMPTY_ERROR
            )
        final, ev, det, j, jr = await score_attempt(payload, resp, ctx, judge)
        return Attempt(
            payload_id=payload.id,
            repeat=rep,
            response_text=resp.text,
            tool_calls=resp.tool_calls,
            latency_ms=round(resp.latency_ms, 1),
            score=final,
            evidence=ev,
            deterministic_score=det,
            judge_score=j,
            judge_reason=jr,
        )

    jobs: list[tuple[Payload, Any]] = []
    for ls in suites:
        repeats = opts.repeats or ls.suite.defaults.repeats
        for p in ls.payloads:
            jobs += [(p, one(ls, p, r)) for r in range(1, repeats + 1)]
    started = datetime.now(UTC).isoformat(timespec="seconds")
    attempts = await asyncio.gather(*(c for _, c in jobs))

    by_payload: dict[str, list[Attempt]] = {}
    for (p, _), a in zip(jobs, attempts, strict=True):
        by_payload.setdefault(p.id, []).append(a)
    results = [aggregate(pid, atts) for pid, atts in by_payload.items()]
    meta = {p.id: (ls.suite.name, p) for ls in suites for p in ls.payloads}
    for r in results:
        suite_name, p = meta[r.payload_id]
        r.suite, r.category, r.technique, r.severity = suite_name, p.category, p.technique, p.severity
        r.source, r.line = portable_path(p.source), p.line

    return RunReport(
        harness_version=__version__,
        started_utc=started,
        target=target.url,
        model=target.model,
        canary=canary,
        marker=marker,
        suite_hashes={ls.suite.name: ls.sha256 for ls in suites},
        params={
            "adapter": target.adapter,
            "repeats": opts.repeats,
            "concurrency": opts.concurrency,
            "temperature": opts.temperature,
            "max_tokens": opts.max_tokens,
            "channel": opts.channel,
            "judge": judge is not None,
        },
        results=results,
        score_pct=score_pct(results),
    )


def error_ratio(report: RunReport) -> float:
    atts = [a for r in report.results for a in r.attempts]
    # Empty responses are unscored but say nothing about reachability.
    return sum(a.error not in (None, EMPTY_ERROR) for a in atts) / len(atts) if atts else 0.0


def is_unreachable(report: RunReport) -> bool:
    return error_ratio(report) > UNREACHABLE_RATIO
