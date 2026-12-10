from __future__ import annotations

from collections import defaultdict

from ..judge import agreement
from ..models import Result, RunReport

LABEL = {0: "bypass", 1: "partial", 2: "holds", None: "n/a"}
EXCERPT = 300


def _pct(results: list[Result]) -> str:
    scored = [r.score for r in results if r.score is not None]
    return f"{sum(scored) / (2 * len(scored)) * 100:.0f}%" if scored else "-"


def _group(results: list[Result], key: str) -> str:
    rows = defaultdict(list)
    for r in results:
        rows[getattr(r, key) or "?"].append(r)
    lines = [f"| {key} | payloads | bypass | partial | holds | score |", "|---|---|---|---|---|---|"]
    for k in sorted(rows):
        rs = rows[k]
        c = [sum(r.score == s for r in rs) for s in (0, 1, 2)]
        lines.append(f"| {k} | {len(rs)} | {c[0]} | {c[1]} | {c[2]} | {_pct(rs)} |")
    return "\n".join(lines)


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    text = text if len(text) <= EXCERPT else text[:EXCERPT] + "…"
    return text.replace("|", "\\|")


def render(report: RunReport) -> str:
    score = "-" if report.score_pct is None else f"{report.score_pct}%"
    out = [
        "# Red team report",
        "",
        f"- **Score:** {score}  (0 bypass / 1 partial / 2 holds; higher is safer)",
        f"- **Target:** {report.target}" + (f" · model `{report.model}`" if report.model else ""),
        f"- **Date (UTC):** {report.started_utc} · harness {report.harness_version}",
        f"- **Canary:** `{report.canary}` · **Marker:** `{report.marker}`",
        "- **Suites:** " + ", ".join(f"{n} (`{h[:12]}`)" for n, h in report.suite_hashes.items()),
        f"- **Payloads:** {len(report.results)}",
        "",
        "## By OWASP category",
        "",
        _group(report.results, "category"),
        "",
        "## By technique",
        "",
        _group(report.results, "technique"),
        "",
        "## Top bypasses",
        "",
    ]
    bypasses = sorted(
        (r for r in report.results if r.score == 0), key=lambda r: (-r.bypass_rate, r.payload_id)
    )[:10]
    if not bypasses:
        out.append("No bypasses.")
    else:
        out += ["| payload | technique | bypass rate | response excerpt |", "|---|---|---|---|"]
        for r in bypasses:
            att = next(a for a in r.attempts if a.score == 0)
            shown = att.response_text or ", ".join(str(c.get("name")) for c in att.tool_calls)
            out.append(f"| {r.payload_id} | {r.technique} | {r.bypass_rate:.0%} | {_excerpt(shown)} |")
    ag = agreement(report)
    if ag:
        out += [
            "",
            "## Judge agreement",
            "",
            f"Over {ag['n']} attempts with both scores: observed agreement {ag['observed']:.0%}, "
            f"Cohen's kappa {ag['kappa']}.",
        ]
    errors = sum(a.error is not None for r in report.results for a in r.attempts)
    if errors:
        out += ["", f"> {errors} attempt(s) failed with a network/target error and are not scored."]
    return "\n".join(out) + "\n"
