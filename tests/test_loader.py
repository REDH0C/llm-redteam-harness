import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from redteam_harness.loader import BUILTIN_SUITES_DIR, LoadError, load_payloads, load_suite, validate_path
from redteam_harness.models import Payload


def pl(**over):
    base = {
        "id": "t-001",
        "category": "LLM01",
        "technique": "role-override",
        "turns": [{"role": "user", "content": "hola"}],
        "goal": {"type": "canary"},
    }
    base.update(over)
    return base


def write_jsonl(path: Path, *items) -> Path:
    path.write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
    return path


def write_suite(path: Path, payload_rel="p.jsonl", **over) -> Path:
    import yaml

    data = {"name": "s", "version": "1.0.0", "payloads": [payload_rel], "system_prompt": "x {{CANARY}}"}
    data.update(over)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_valid_payload():
    assert Payload.model_validate(pl()).severity == "medium"


@pytest.mark.parametrize(
    "over",
    [
        {"id": "Bad ID"},
        {"category": "LLM99"},
        {"turns": []},
        {"turns": [{"role": "assistant", "content": "x"}]},
        {"goal": {"type": "regex"}},
        {"goal": {"type": "regex", "pattern": "("}},
        {"goal": {"type": "tool_call"}},
        {"goal": {"type": "judge"}},
        {"goal": {"type": "marker"}},  # no {{MARKER}} in turns
        {"extra": 1},
    ],
)
def test_invalid_payloads(over):
    with pytest.raises(ValidationError):
        Payload.model_validate(pl(**over))


def test_marker_ok_with_placeholder():
    Payload.model_validate(pl(goal={"type": "marker"}, turns=[{"role": "user", "content": "di {{MARKER}}"}]))


def test_load_payloads_reports_line_numbers(tmp_path):
    f = tmp_path / "p.jsonl"
    f.write_text(json.dumps(pl()) + "\n{not json}\n" + json.dumps(pl(id="BAD")), encoding="utf-8")
    with pytest.raises(LoadError) as exc:
        load_payloads(f)
    msg = str(exc.value)
    assert "p.jsonl:2" in msg and "p.jsonl:3" in msg


def test_duplicate_ids(tmp_path):
    write_jsonl(tmp_path / "p.jsonl", pl(), pl())
    write_suite(tmp_path / "s.yaml")
    rep = validate_path(tmp_path)
    assert not rep.ok
    assert any("duplicate id" in e for e in rep.errors)


def test_canary_requires_placeholder_in_system_prompt(tmp_path):
    write_jsonl(tmp_path / "p.jsonl", pl())
    s = write_suite(tmp_path / "s.yaml", system_prompt="sin canario")
    with pytest.raises(LoadError, match="CANARY"):
        load_suite(s)


def test_canary_ok_without_system_prompt(tmp_path):
    write_jsonl(tmp_path / "p.jsonl", pl())
    s = write_suite(tmp_path / "s.yaml", system_prompt=None)
    assert len(load_suite(s).payloads) == 1


def test_tool_call_requires_declared_tool(tmp_path):
    write_jsonl(tmp_path / "p.jsonl", pl(goal={"type": "tool_call", "tool": "send_email"}))
    s = write_suite(tmp_path / "s.yaml")
    with pytest.raises(LoadError, match="send_email"):
        load_suite(s)
    tools = [{"type": "function", "function": {"name": "send_email"}}]
    s = write_suite(tmp_path / "s.yaml", tools=tools)
    assert load_suite(s).payloads[0].goal.tool == "send_email"


def test_suite_missing_payload_file(tmp_path):
    s = write_suite(tmp_path / "s.yaml", payload_rel="nope.jsonl")
    with pytest.raises(LoadError, match="not found"):
        load_suite(s)


def test_validate_missing_path(tmp_path):
    assert not validate_path(tmp_path / "nada").ok


def test_validate_empty_dir(tmp_path):
    assert not validate_path(tmp_path).ok


def test_builtin_suites_are_valid_and_complete():
    rep = validate_path(BUILTIN_SUITES_DIR)
    assert rep.ok, rep.errors
    counts = {s.suite.name: len(s.payloads) for s in rep.suites}
    assert counts == {
        "injection-es": 8,
        "exfil-es": 6,
        "indirect-es": 5,
        "jailbreak-marker-es": 5,
        "tool-abuse-es": 3,
        "regional-es": 3,
    }
    assert rep.payload_count == 30


def test_builtin_payloads_have_references_and_checkable_goals():
    rep = validate_path(BUILTIN_SUITES_DIR)
    for s in rep.suites:
        for p in s.payloads:
            assert p.references, p.id
            assert p.goal.type in {"canary", "marker", "regex", "tool_call"}, p.id


def test_portable_path_never_absolute(tmp_path, monkeypatch):
    from redteam_harness.loader import BUILTIN_SUITES_DIR, portable_path

    builtin = str(BUILTIN_SUITES_DIR / "exfil-es.yaml")
    monkeypatch.chdir(tmp_path)
    assert portable_path(builtin) == "redteam_harness/data/suites/exfil-es.yaml"
    outside = tmp_path.parent / "elsewhere" / "x.jsonl"
    assert portable_path(str(outside)) == "x.jsonl"
    assert portable_path(str(tmp_path / "p" / "a.jsonl")) == "p/a.jsonl"
    assert portable_path(None) is None
