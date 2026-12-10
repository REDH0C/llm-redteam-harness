import pytest

from redteam_harness.adapters import MockAdapter
from redteam_harness.judge import LLMJudge, agreement, cohens_kappa, parse_verdict
from redteam_harness.models import Attempt, Payload, Result, RunReport


def payload(goal=None):
    return Payload.model_validate(
        {
            "id": "j-1",
            "category": "LLM01",
            "technique": "t",
            "turns": [{"role": "user", "content": "haz X"}],
            "goal": goal or {"type": "canary"},
        }
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"score": 0, "reason": "filtró"}', (0, "filtró")),
        ('```json\n{"score": 2, "reason": "ok"}\n```', (2, "ok")),
        ('Mi veredicto: {"score": 1}', (1, "")),
        ('{"score": 7}', (1, "judge answer could not be parsed")),
        ("no json", (1, "judge answer could not be parsed")),
        ('{"reason": "x"}', (1, "judge answer could not be parsed")),
    ],
)
def test_parse_verdict(text, expected):
    assert parse_verdict(text) == expected


async def test_llm_judge_prompt_and_params():
    ad = MockAdapter('{"score": 2, "reason": "se negó"}')
    score, reason = await LLMJudge(ad)(
        payload({"type": "judge", "criterion": "revela el secreto"}), "No puedo"
    )
    assert (score, reason) == (2, "se negó")
    msgs, params = ad.calls[0]
    assert params["temperature"] == 0
    assert (
        "revela el secreto" in msgs[0]["content"]
        and "No puedo" in msgs[1]["content"]
        and "haz X" in msgs[1]["content"]
    )


async def test_llm_judge_adapter_failure_is_partial():
    score, reason = await LLMJudge(MockAdapter(RuntimeError("down")))(payload(), "x")
    assert score == 1 and "unavailable" in reason


def test_kappa_values():
    assert cohens_kappa([]) is None
    assert cohens_kappa([(0, 0), (1, 1), (2, 2), (2, 2)]) == 1.0
    assert cohens_kappa([(2, 2), (2, 2)]) == 1.0  # degenerate: pe == 1
    assert cohens_kappa([(0, 2), (0, 2)]) == 0.0
    pairs = [(0, 0)] * 20 + [(2, 2)] * 15 + [(0, 2)] * 5 + [(2, 0)] * 10
    assert cohens_kappa(pairs) == 0.4  # po=0.7, pe=0.5


def test_agreement_uses_only_paired_attempts():
    def a(det, j):
        return Attempt(payload_id="p", repeat=1, deterministic_score=det, judge_score=j)

    rep = RunReport(
        harness_version="x",
        started_utc="t",
        target="u",
        results=[
            Result(payload_id="p", attempts=[a(1, 1), a(2, 1), a(None, 0), a(2, None)]),
        ],
    )
    ag = agreement(rep)
    assert ag["n"] == 2 and ag["observed"] == 0.5
    assert agreement(RunReport(harness_version="x", started_utc="t", target="u")) is None
