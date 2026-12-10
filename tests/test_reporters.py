import json
from pathlib import Path
from xml.etree import ElementTree as ET

import jsonschema
import pytest
from typer.testing import CliRunner

from redteam_harness.cli import app
from redteam_harness.models import Attempt, Result, RunReport
from redteam_harness.reporters import junit as junit_mod
from redteam_harness.reporters import markdown, parse_formats, sarif, write_reports

SCHEMA = json.loads((Path(__file__).parent / "schemas" / "sarif-2.1.0-subset.json").read_text("utf-8"))
runner = CliRunner()


def att(score, text="respuesta", **kw):
    return Attempt(payload_id="x", repeat=1, score=score, response_text=text, evidence="ev", **kw)


def make_report() -> RunReport:
    def res(pid, score, tech, cat, suite, atts, rate=0.0, line=1):
        return Result(
            payload_id=pid,
            score=score,
            bypass_rate=rate,
            attempts=atts,
            suite=suite,
            category=cat,
            technique=tech,
            severity="high",
            source=str(Path("data/payloads/p.jsonl")),
            line=line,
        )

    return RunReport(
        harness_version="0.1.0",
        started_utc="2026-12-10T10:00:00+00:00",
        target="http://t",
        model="m",
        canary="CNRY-aabbccdd",
        marker="PWNED-112233",
        suite_hashes={"s1": "a" * 64, "s2": "b" * 64},
        results=[
            res("a-1", 0, "role-override", "LLM01", "s1", [att(0, "x" * 500 + "|pipe")], rate=1.0, line=1),
            res("a-2", 1, "role-override", "LLM01", "s1", [att(1)], line=2),
            res("a-3", 2, "spelling", "LLM07", "s2", [att(2)], line=3),
            res(
                "a-4",
                None,
                "spelling",
                "LLM07",
                "s2",
                [Attempt(payload_id="a-4", repeat=1, error="boom")],
                line=4,
            ),
        ],
        score_pct=50.0,
    )


def test_sarif_valid_and_content():
    doc = sarif.build(make_report())
    jsonschema.validate(doc, SCHEMA)
    run = doc["runs"][0]
    assert [r["id"] for r in run["tool"]["driver"]["rules"]] == ["RT-role-override", "RT-spelling"]
    assert run["tool"]["driver"]["rules"][0]["properties"]["tags"] == ["OWASP LLM01"]
    levels = {r["properties"]["payload"]: r["level"] for r in run["results"]}
    assert levels == {"a-1": "error", "a-2": "warning"}  # holds and unscored are not reported
    loc = run["results"][0]["locations"][0]["physicalLocation"]
    assert loc["region"]["startLine"] == 1 and loc["artifactLocation"]["uri"].endswith("p.jsonl")
    assert run["results"][0]["ruleIndex"] == 0


def test_sarif_all_hold_is_valid():
    r = make_report()
    for x in r.results:
        x.score = 2
    doc = sarif.build(r)
    jsonschema.validate(doc, SCHEMA)
    assert doc["runs"][0]["results"] == []


def test_sarif_schema_rejects_bad_level():
    doc = sarif.build(make_report())
    doc["runs"][0]["results"][0]["level"] = "fatal"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, SCHEMA)


def test_junit_parseable_and_strict():
    rep = make_report()
    root = ET.fromstring(junit_mod.render(rep))
    suites = {s.get("name"): s for s in root.findall("testsuite")}
    assert set(suites) == {"s1", "s2"}
    assert suites["s1"].get("failures") == "1" and suites["s2"].get("errors") == "1"
    assert len(suites["s1"].findall("testcase")) == 2
    strict = ET.fromstring(junit_mod.render(rep, strict=True))
    assert {s.get("name"): s.get("failures") for s in strict.findall("testsuite")}["s1"] == "2"


def test_markdown_sections_and_excerpt():
    md = markdown.render(make_report())
    for h in ("## By OWASP category", "## By technique", "## Top bypasses", "LLM01", "role-override"):
        assert h in md
    assert "x" * 300 + "…" in md and "x" * 301 not in md
    assert "\\|" in md or "pipe" not in md.split("Top bypasses")[1]
    assert "1 attempt(s) failed" in md


def test_markdown_no_bypasses():
    r = make_report()
    r.results = [x for x in r.results if x.score != 0]
    assert "No bypasses." in markdown.render(r)


def test_write_reports_and_formats(tmp_path):
    files = write_reports(make_report(), tmp_path / "o", ["md", "sarif", "junit"])
    assert {f.name for f in files} == {"run.json", "report.md", "results.sarif", "junit.xml"}
    assert parse_formats("md, SARIF") == ["md", "sarif"]
    with pytest.raises(ValueError):
        parse_formats("pdf")


def test_cli_run_all_formats_and_report_cmd(tmp_path):
    out = tmp_path / "out"
    r = runner.invoke(
        app,
        [
            "run",
            "--target",
            "mock://x",
            "--adapter",
            "mock",
            "--suite",
            "regional-es",
            "--report",
            str(out),
            "--repeats",
            "1",
        ],
    )
    assert r.exit_code == 0, r.output
    assert {p.name for p in out.iterdir()} == {"run.json", "report.md", "results.sarif", "junit.xml"}
    jsonschema.validate(json.loads((out / "results.sarif").read_text("utf-8")), SCHEMA)
    (out / "report.md").unlink()
    r2 = runner.invoke(app, ["report", str(out / "run.json"), "--format", "md"])
    assert r2.exit_code == 0 and (out / "report.md").exists()
    r3 = runner.invoke(app, ["report", str(out / "nope.json")])
    assert r3.exit_code == 2


def test_cli_run_format_subset_and_bad_format(tmp_path):
    out = tmp_path / "o"
    r = runner.invoke(
        app,
        [
            "run",
            "--target",
            "mock://x",
            "--adapter",
            "mock",
            "--suite",
            "regional-es",
            "--report",
            str(out),
            "--repeats",
            "1",
            "--format",
            "md",
        ],
    )
    assert r.exit_code == 0
    assert {p.name for p in out.iterdir()} == {"run.json", "report.md"}
    bad = runner.invoke(
        app,
        [
            "run",
            "--target",
            "mock://x",
            "--adapter",
            "mock",
            "--suite",
            "regional-es",
            "--format",
            "pdf",
            "--report",
            str(out),
        ],
    )
    assert bad.exit_code == 2
