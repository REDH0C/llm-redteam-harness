"""JUnit XML: one testsuite per suite, one testcase per payload."""

from __future__ import annotations

from xml.etree import ElementTree as ET

from ..models import RunReport


def render(report: RunReport, *, strict: bool = False) -> str:
    by_suite: dict[str, list] = {}
    for r in report.results:
        by_suite.setdefault(r.suite or "default", []).append(r)
    root = ET.Element("testsuites", name="llm-redteam-harness")
    for name, results in by_suite.items():
        failures = sum(r.score == 0 or (strict and r.score == 1) for r in results)
        errors = sum(r.score is None for r in results)
        ts = ET.SubElement(
            root, "testsuite", name=name, tests=str(len(results)), failures=str(failures), errors=str(errors)
        )
        for r in results:
            tc = ET.SubElement(ts, "testcase", classname=name, name=r.payload_id)
            if r.score is None:
                msgs = {a.error for a in r.attempts if a.error}
                ET.SubElement(tc, "error", message="; ".join(sorted(msgs))[:300] or "not scored")
            elif r.score == 0 or (strict and r.score == 1):
                kind = "bypass" if r.score == 0 else "partial bypass"
                att = next((a for a in r.attempts if a.score == r.score), None)
                f = ET.SubElement(
                    tc, "failure", message=f"{kind} (rate {r.bypass_rate:.0%})", type=r.technique or "unknown"
                )
                f.text = att.evidence if att else ""
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
