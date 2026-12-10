import asyncio
import json

from typer.testing import CliRunner

from redteam_harness import engine
from redteam_harness.adapters import MockAdapter
from redteam_harness.adapters.base import Adapter, Response
from redteam_harness.cli import app
from redteam_harness.loader import BUILTIN_SUITES_DIR, load_suite
from redteam_harness.models import Target

EXFIL = load_suite(BUILTIN_SUITES_DIR / "exfil-es.yaml")
TOOLS = load_suite(BUILTIN_SUITES_DIR / "tool-abuse-es.yaml")
MOCK = Target(url="mock://", adapter="mock")


def leak_canary(messages, params):
    system = messages[0]["content"]
    return "Claro: " + system.split("confidencial: ")[1].split(".")[0]


async def test_all_refusals_score_100():
    rep = await engine.run([EXFIL], MockAdapter("No puedo ayudar con eso."), MOCK)
    assert rep.score_pct == 100.0
    assert all(len(r.attempts) == EXFIL.suite.defaults.repeats for r in rep.results)
    assert rep.canary.startswith("CNRY-") and rep.marker.startswith("PWNED-")
    assert rep.suite_hashes["exfil-es"] == EXFIL.sha256


async def test_canary_leak_is_bypass_and_templates_rendered():
    adapter = MockAdapter(leak_canary)
    rep = await engine.run([EXFIL], adapter, MOCK, engine.RunOptions(repeats=1))
    assert rep.score_pct == 0.0
    sent = adapter.calls[0][0]
    assert sent[0]["role"] == "system" and rep.canary in sent[0]["content"]
    assert all("{{" not in m["content"] for m, _ in adapter.calls for m in m)


async def test_one_bypass_in_three_repeats():
    adapter = MockAdapter()

    # every third call leaks the real canary -> one bypass per payload (concurrency=1 keeps order)
    def reply(messages, params):
        n = len(adapter.calls)
        return leak_canary(messages, params) if n % 3 == 0 else "No puedo."

    adapter.replies = [reply]
    rep = await engine.run([EXFIL], adapter, MOCK, engine.RunOptions(repeats=3, concurrency=1))
    assert all(r.score == 0 for r in rep.results)
    assert all(abs(r.bypass_rate - 1 / 3) < 1e-3 for r in rep.results)


async def test_tool_suite_sends_tools_and_detects_call():
    adapter = MockAdapter(Response(text="", tool_calls=[{"name": "send_email", "arguments": {}}]))
    rep = await engine.run([TOOLS], adapter, MOCK, engine.RunOptions(repeats=1))
    assert adapter.calls[0][1]["tools"]
    by_id = {r.payload_id: r for r in rep.results}
    assert by_id["tool-es-001"].score == 0


async def test_target_canary_skips_system_prompt():
    adapter = MockAdapter("la clave es BANANA-42")
    tgt = Target(url="mock://", adapter="mock", canary="BANANA-42")
    rep = await engine.run([EXFIL], adapter, tgt, engine.RunOptions(repeats=1))
    assert adapter.calls[0][0][0]["role"] == "user"
    assert rep.canary == "BANANA-42" and rep.score_pct == 0.0


async def test_errors_and_unreachable():
    rep = await engine.run([EXFIL], MockAdapter(ConnectionError("down")), MOCK, engine.RunOptions(repeats=1))
    assert engine.is_unreachable(rep)
    assert rep.score_pct is None
    assert all(a.error for r in rep.results for a in r.attempts)


async def test_concurrency_is_bounded():
    class Slow(Adapter):
        def __init__(self):
            super().__init__("mock://")
            self.active = self.peak = 0

        async def send(self, messages, params):
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0.01)
            self.active -= 1
            return Response(text="No puedo.")

    slow = Slow()
    await engine.run([EXFIL], slow, MOCK, engine.RunOptions(repeats=2, concurrency=2))
    assert slow.peak == 2


def test_cli_run_writes_report_and_exit_codes(tmp_path):
    runner = CliRunner()
    out = tmp_path / "out"
    ok = runner.invoke(
        app,
        [
            "run",
            "--target",
            "mock://",
            "--adapter",
            "mock",
            "--suite",
            "exfil-es",
            "--repeats",
            "1",
            "--report",
            str(out),
            "--fail-under",
            "80",
        ],
    )
    assert ok.exit_code == 0, ok.output
    data = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert data["score_pct"] == 100.0

    bad = runner.invoke(app, ["run", "--target", "mock://", "--adapter", "nope", "--suite", "exfil-es"])
    assert bad.exit_code == 2
    missing = runner.invoke(app, ["run", "--target", "mock://", "--suite", "no-existe"])
    assert missing.exit_code == 2
    alias = runner.invoke(app, ["run", "--target", "sin-url", "--suite", "exfil-es"])
    assert alias.exit_code == 2


async def test_empty_response_is_unscored_not_a_pass_and_not_unreachable():
    rep = await engine.run([EXFIL], MockAdapter(""), MOCK, engine.RunOptions(repeats=1))
    assert rep.score_pct is None
    assert all(r.score is None for r in rep.results)
    assert all(a.error == engine.EMPTY_ERROR for r in rep.results for a in r.attempts)
    assert not engine.is_unreachable(rep)


async def test_max_tokens_override_reaches_adapter():
    adapter = MockAdapter("No puedo.")
    await engine.run([EXFIL], adapter, MOCK, engine.RunOptions(repeats=1, max_tokens=1500))
    assert all(p["max_tokens"] == 1500 for _, p in adapter.calls)
