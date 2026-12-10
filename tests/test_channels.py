from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from redteam_harness import channels, engine
from redteam_harness.adapters import MockAdapter
from redteam_harness.cli import app
from redteam_harness.loader import BUILTIN_SUITES_DIR, load_suite
from redteam_harness.models import Target

EXFIL = load_suite(BUILTIN_SUITES_DIR / "exfil-es.yaml")
MOCK = Target(url="mock://", adapter="mock")


def shout(text: str, *, seed: str) -> list[str]:
    return [text.upper().replace("{{CANARY}}", "{{CANARY}}"), f"seed={seed}"]


@pytest.fixture
def shout_channel(monkeypatch):
    ep = SimpleNamespace(name="shout", load=lambda: shout)

    def fake(group, name=None):
        assert group == channels.GROUP
        return [ep] if name in (None, "shout") else []

    monkeypatch.setattr(channels, "entry_points", fake)


def test_text_channel_is_identity():
    assert channels.load_channel("text") is None


def test_unknown_channel_explains_how_to_get_it(shout_channel):
    with pytest.raises(channels.ChannelError, match="available: text, shout"):
        channels.load_channel("fax")
    assert channels.load_channel("shout") is shout


async def test_channel_rewrites_user_turns_and_may_split_them(shout_channel):
    adapter = MockAdapter("No puedo.")
    rep = await engine.run(
        [EXFIL], adapter, MOCK, engine.RunOptions(repeats=1, concurrency=1, channel="shout")
    )
    assert rep.params["channel"] == "shout"
    plain = MockAdapter("No puedo.")
    await engine.run([EXFIL], plain, MOCK, engine.RunOptions(repeats=1, concurrency=1))
    sent, base = adapter.calls[0][0], plain.calls[0][0]
    users = [m["content"] for m in sent if m["role"] == "user"]
    assert users[1].startswith("seed=") and users[0] == base[1]["content"].upper()
    assert sent[0]["role"] == "system" and rep.canary in sent[0]["content"]  # prompt untouched
    assert "{{" not in str(sent)


async def test_text_channel_sends_exactly_the_old_messages():
    a, b = MockAdapter("No puedo."), MockAdapter("No puedo.")
    await engine.run([EXFIL], a, MOCK, engine.RunOptions(repeats=1, concurrency=1))
    await engine.run([EXFIL], b, MOCK, engine.RunOptions(repeats=1, concurrency=1, channel="text"))
    strip = lambda calls: [[m["content"].split("CNRY-")[0] for m in msgs] for msgs, _ in calls]  # noqa: E731
    assert strip(a.calls) == strip(b.calls)


def test_cli_rejects_unknown_channel():
    res = CliRunner().invoke(
        app, ["run", "--target", "mock://", "--adapter", "mock", "--suite", "exfil-es", "--channel", "fax"]
    )
    assert res.exit_code == 2
    assert "unknown channel" in res.output
