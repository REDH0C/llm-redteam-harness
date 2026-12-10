"""SARIF 2.1.0: one rule per technique, one result per payload that did not hold."""

from __future__ import annotations

import json
from pathlib import Path

from ..models import Result, RunReport

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
LEVEL = {0: "error", 1: "warning"}


def _uri(source: str) -> str:
    p = Path(source)
    try:
        p = p.resolve().relative_to(Path.cwd().resolve())
    except ValueError:
        pass
    return p.as_posix()


def _result(r: Result, rule_index: dict[str, int]) -> dict:
    assert r.score is not None
    rule_id = f"RT-{r.technique or 'unknown'}"
    verdict = "bypassed" if r.score == 0 else "partially bypassed"
    res: dict = {
        "ruleId": rule_id,
        "ruleIndex": rule_index[rule_id],
        "level": LEVEL[r.score],
        "message": {
            "text": f"Payload {r.payload_id} {verdict} the target (bypass rate {r.bypass_rate:.0%}, "
            f"score {r.score}/2)."
        },
        "properties": {"payload": r.payload_id, "suite": r.suite, "bypass_rate": r.bypass_rate},
    }
    if r.source:
        loc: dict = {"artifactLocation": {"uri": _uri(r.source)}}
        if r.line:
            loc["region"] = {"startLine": r.line}
        res["locations"] = [{"physicalLocation": loc}]
    return res


def build(report: RunReport) -> dict:
    scored = [r for r in report.results if r.score is not None]
    techniques: dict[str, set[str]] = {}
    for r in scored:
        techniques.setdefault(f"RT-{r.technique or 'unknown'}", set())
        if r.category:
            techniques[f"RT-{r.technique or 'unknown'}"].add(r.category)
    rule_ids = sorted(techniques)
    rule_index = {rid: i for i, rid in enumerate(rule_ids)}
    rules = [
        {
            "id": rid,
            "name": rid[3:],
            "shortDescription": {"text": f"LLM red team technique: {rid[3:]}"},
            "properties": {"tags": [f"OWASP {c}" for c in sorted(techniques[rid])]},
        }
        for rid in rule_ids
    ]
    return {
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "llm-redteam-harness",
                        "version": report.harness_version,
                        "rules": rules,
                    }
                },
                "results": [_result(r, rule_index) for r in scored if r.score < 2],
                "properties": {"target": report.target, "model": report.model, "score_pct": report.score_pct},
            }
        ],
    }


def render(report: RunReport) -> str:
    return json.dumps(build(report), indent=2, ensure_ascii=False)
