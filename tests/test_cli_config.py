import pytest
from typer.testing import CliRunner

from redteam_harness.cli import app
from redteam_harness.config import ConfigError, expand_env, load_config
from redteam_harness.loader import BUILTIN_SUITES_DIR

runner = CliRunner()


def test_validate_ok():
    r = runner.invoke(app, ["validate", str(BUILTIN_SUITES_DIR)])
    assert r.exit_code == 0
    assert "30 payload" in r.output


def test_validate_fail_exit_2(tmp_path):
    (tmp_path / "p.jsonl").write_text("{broken", encoding="utf-8")
    r = runner.invoke(app, ["validate", str(tmp_path)])
    assert r.exit_code == 2


def test_list_suites():
    r = runner.invoke(app, ["list-suites"])
    assert r.exit_code == 0
    for name in ("injection-es", "exfil-es", "indirect-es", "tool-abuse-es"):
        assert name in r.output


def test_version():
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0 and "0.1.0" in r.output


def test_expand_env():
    assert expand_env({"a": ["x-${K}"]}, {"K": "v"}) == {"a": ["x-v"]}
    with pytest.raises(ConfigError):
        expand_env("${MISSING}", {})


def test_load_config(tmp_path):
    f = tmp_path / "redteam.yaml"
    f.write_text(
        "targets:\n  local:\n    url: http://localhost:11434\n    adapter: ollama\n    model: llama3\n"
        "  prod:\n    url: https://x.example\n    headers: {X-Key: '${KEY}'}\n",
        encoding="utf-8",
    )
    t = load_config(f, {"KEY": "s3"})
    assert t["local"].adapter == "ollama"
    assert t["prod"].headers["X-Key"] == "s3"


def test_load_config_errors(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text("targets:\n  a:\n    url: x\n    bogus: 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(f, {})
    with pytest.raises(ConfigError):
        load_config(tmp_path / "none.yaml", {})


def test_suite_names_fall_back_to_local_suites_dir(tmp_path, monkeypatch):
    from redteam_harness.cli import _resolve_suites
    from redteam_harness.loader import BUILTIN_SUITES_DIR

    (tmp_path / "suites").mkdir()
    (tmp_path / "suites" / "my-pack.yaml").write_text("name: x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    got = _resolve_suites("my-pack,exfil-es")
    assert got[0].as_posix() == "suites/my-pack.yaml"
    assert got[1] == BUILTIN_SUITES_DIR / "exfil-es.yaml"  # built-in names keep priority
