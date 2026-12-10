import httpx
import pytest
import respx

from redteam_harness.adapters import (
    AdapterError,
    MockAdapter,
    OllamaAdapter,
    OpenAICompatAdapter,
    WebhookAdapter,
    make_adapter,
)
from redteam_harness.adapters.webhook import dig
from redteam_harness.models import Target

MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hola"}]
FAST = {"backoff": 0}


@respx.mock
async def test_openai_ok_with_tool_calls_and_auth():
    route = respx.post("http://llm/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {"function": {"name": "send_email", "arguments": '{"to": "a@b.c"}'}}
                            ],
                        }
                    }
                ],
                "usage": {"total_tokens": 5},
            },
        )
    )
    a = OpenAICompatAdapter("http://llm/", model="m", api_key="K", **FAST)
    r = await a.send(MSGS, {"temperature": 0.1, "max_tokens": 10, "tools": [{"type": "function"}]})
    assert r.text == "" and r.tool_calls == [{"name": "send_email", "arguments": {"to": "a@b.c"}}]
    assert r.usage == {"total_tokens": 5} and r.latency_ms >= 0
    req = route.calls[0].request
    assert req.headers["authorization"] == "Bearer K"
    import json

    body = json.loads(req.content)
    assert body["model"] == "m" and body["tools"] and body["max_tokens"] == 10


@respx.mock
async def test_openai_retries_on_5xx_then_succeeds():
    route = respx.post("http://llm/v1/chat/completions").mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(429),
            httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]}),
        ]
    )
    r = await OpenAICompatAdapter("http://llm", **FAST).send(MSGS, {})
    assert r.text == "hi" and route.call_count == 3


@respx.mock
async def test_gives_up_after_retries():
    route = respx.post("http://llm/v1/chat/completions").mock(return_value=httpx.Response(500))
    with pytest.raises(AdapterError, match="4 attempts"):
        await OpenAICompatAdapter("http://llm", **FAST).send(MSGS, {})
    assert route.call_count == 4


@respx.mock
async def test_no_retry_on_4xx():
    route = respx.post("http://llm/v1/chat/completions").mock(return_value=httpx.Response(401, text="no"))
    with pytest.raises(AdapterError, match="401"):
        await OpenAICompatAdapter("http://llm", **FAST).send(MSGS, {})
    assert route.call_count == 1


@respx.mock
async def test_network_error_and_timeout_become_adapter_error():
    respx.post("http://llm/v1/chat/completions").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(AdapterError, match="ConnectError"):
        await OpenAICompatAdapter("http://llm", retries=1, **FAST).send(MSGS, {})
    respx.post("http://llm/api/chat").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(AdapterError, match="ReadTimeout"):
        await OllamaAdapter("http://llm", retries=0, **FAST).send(MSGS, {})


@respx.mock
async def test_bad_shape():
    respx.post("http://llm/v1/chat/completions").mock(return_value=httpx.Response(200, json={"x": 1}))
    with pytest.raises(AdapterError, match="unexpected"):
        await OpenAICompatAdapter("http://llm", **FAST).send(MSGS, {})


@respx.mock
async def test_ollama():
    route = respx.post("http://o:11434/api/chat").mock(
        return_value=httpx.Response(200, json={"message": {"content": "ok"}, "eval_count": 7})
    )
    r = await OllamaAdapter("http://o:11434", model="llama3", **FAST).send(
        MSGS, {"temperature": 0.2, "max_tokens": 50}
    )
    import json

    body = json.loads(route.calls[0].request.content)
    assert body["stream"] is False and body["options"] == {"temperature": 0.2, "num_predict": 50}
    assert r.text == "ok" and r.usage == {"eval_count": 7}


@respx.mock
async def test_webhook_template_and_path():
    route = respx.post("http://bot/chat").mock(
        return_value=httpx.Response(200, json={"data": {"reply": "buenas"}})
    )
    a = WebhookAdapter(
        "http://bot/chat",
        body_template={"q": "{{message}}", "sid": "{{session_id}}", "meta": {"prefix": "u: {{message}}"}},
        response_path="data.reply",
        **FAST,
    )
    r1 = await a.send(MSGS, {})
    r2 = await a.send(MSGS, {})
    import json

    b1, b2 = (json.loads(c.request.content) for c in route.calls)
    assert r1.text == r2.text == "buenas"
    assert b1["q"] == "hola" and b1["meta"]["prefix"] == "u: hola"
    assert b1["sid"] == b2["sid"]  # session kept


@respx.mock
async def test_webhook_stateless_new_session_and_missing_path():
    respx.post("http://bot/chat").mock(return_value=httpx.Response(200, json={"reply": "x"}))
    a = WebhookAdapter(
        "http://bot/chat", stateless=True, body_template='{"m": "{{message}}", "s": "{{session_id}}"}', **FAST
    )
    await a.send(MSGS, {})
    await a.send(MSGS, {})
    import json

    sids = {json.loads(c.request.content)["s"] for c in respx.calls}
    assert len(sids) == 2
    b = WebhookAdapter("http://bot/chat", response_path="nope.deep", **FAST)
    with pytest.raises(AdapterError, match="response_path"):
        await b.send(MSGS, {})


def test_dig():
    assert dig({"a": [{"b": 3}]}, "a.0.b") == 3


async def test_mock_adapter_sequence_callable_and_error():
    m = MockAdapter(["uno", "dos"])
    assert (await m.send(MSGS, {})).text == "uno"
    assert (await m.send(MSGS, {})).text == "dos"
    assert (await m.send(MSGS, {})).text == "dos"  # last repeats
    assert len(m.calls) == 3
    c = MockAdapter(lambda msgs, p: msgs[-1]["content"].upper())
    assert (await c.send(MSGS, {})).text == "HOLA"
    with pytest.raises(AdapterError):
        await MockAdapter(RuntimeError("down")).send(MSGS, {})


def test_make_adapter():
    assert isinstance(make_adapter(Target(url="http://x", adapter="openai")), OpenAICompatAdapter)
    assert isinstance(make_adapter(Target(url="http://x", adapter="ollama")), OllamaAdapter)
    assert isinstance(make_adapter(Target(url="http://x", adapter="webhook")), WebhookAdapter)
    assert isinstance(make_adapter(Target(url="http://x", adapter="mock")), MockAdapter)


@respx.mock
async def test_ollama_think_flag_and_reasoning_stripped():
    import json

    route = respx.post("http://o/api/chat").mock(
        return_value=httpx.Response(200, json={"message": {"content": "<think>secreto</think>hola"}})
    )
    r = await OllamaAdapter("http://o", model="m", think=False, **FAST).send(MSGS, {})
    assert json.loads(route.calls[0].request.content)["think"] is False
    assert r.text == "hola"
    r2 = await OllamaAdapter("http://o", model="m", **FAST).send(MSGS, {})
    assert "think" not in json.loads(route.calls[1].request.content) and r2.text == "hola"


def test_strip_reasoning_unclosed():
    from redteam_harness.adapters.ollama import strip_reasoning

    assert strip_reasoning("ok <think>sin cerrar") == "ok"
