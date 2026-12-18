"""All external model traffic in these tests is intercepted in-process."""

import json
from functools import partial

import httpx
import pytest

from backend import db, models, official

QWEN = "qwen-official"
DEEP = "deepseek-official"
KEYS = {QWEN: "sk-ws-only-a-test-qwen", DEEP: "sk-only-a-test-deepseek"}
URLS = {
    QWEN: "https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions",
    DEEP: "https://api.deepseek.com/chat/completions",
}


def save(client, mid, **changes):
    return client.put(
        f"/api/models/{mid}/official",
        json={"temperature": 0.3, "max_tokens": 8192, "thinking": True} | changes,
    )


def probe(client, mid):
    return client.post(
        f"/api/models/{mid}/test", json={"input": "不要转发这条自定义数据"}
    )


def config(client, mid):
    res = client.get("/api/state")
    assert "key_cipher" not in res.text and all(
        k not in res.text for k in KEYS.values()
    )
    return next(m for m in res.json()["models"] if m["id"] == mid)


@pytest.fixture(autouse=True)
def provider(client, monkeypatch):
    captured = []
    reply = {"content": "21", "reasoning_content": "不得返回思考文本"}
    result = {
        "choices": [{"message": reply, "finish_reason": "stop"}],
        "usage": {"total_tokens": 29},
    }
    response = {"status": 200, "body": result}

    def handle(request):
        captured.append(request)
        if response["status"] == "timeout":
            raise httpx.ReadTimeout("test")
        return httpx.Response(response["status"], json=response["body"])

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(httpx, "Client", partial(httpx.Client, transport=transport))
    for mid in KEYS:
        assert save(client, mid, clear_key=True).status_code == 200
    yield captured, response


def test_initial_connections_and_boundaries(client, provider):
    requests, _ = provider
    for mid, key in KEYS.items():
        assert not config(client, mid)["has_key"]
        assert probe(client, mid).status_code == 422
        assert save(client, mid, key="sk-sp-plan-not-allowed").status_code == 422
        assert save(client, mid, key=key, clear_key=True).status_code == 422
        assert save(client, mid, max_tokens=16385).status_code == 422
        assert save(client, mid, endpoint="https://example.org/").status_code == 422
        assert (
            client.put(
                f"/api/models/{mid}",
                json={
                    "name": "change",
                    "model": "changed",
                    "endpoint": "https://example.org",
                    "provider": "compatible",
                },
            ).status_code
            == 422
        )
    assert save(client, DEEP, key=KEYS[QWEN]).status_code == 422
    assert save(client, "qwen", key=KEYS[QWEN]).status_code == 404
    assert not requests
    bindings = {
        a["id"]: a["model_id"] for a in client.get("/api/state").json()["agents"]
    }
    assert bindings == {"relay": "qwen", "lookup": "qwen", "Math_Proof_Agent": DEEP}


@pytest.mark.parametrize("mid", [QWEN, DEEP])
def test_official_probe_and_storage(client, provider, mid):
    requests, _ = provider
    for profile, key in KEYS.items():
        res = save(client, profile, key=key)
        assert res.status_code == 200 and key not in res.text
    with db.connect() as conn:
        official.provision(conn)
    stored = db.one("SELECT key_cipher FROM models WHERE id=%s", (mid,))["key_cipher"]
    assert (
        KEYS[mid] not in stored
        and models.cipher().decrypt(stored.encode()).decode() == KEYS[mid]
    )
    assert not requests and config(client, mid)["probe_status"] is None
    assert probe(client, mid).json() == {"answer": "21"}
    assert len(requests) == 1
    req = requests[0]
    assert str(req.url) == URLS[mid]
    assert req.headers["authorization"] == "Bearer " + KEYS[mid]
    assert req.extensions["timeout"]["read"] > 20
    body = json.loads(req.content)
    assert body["messages"] == [
        {"role": "system", "content": "简洁作答。"},
        {"role": "user", "content": official.QUESTION},
    ]
    if mid == QWEN:
        assert body["model"] == "qwen4-max" and body["enable_thinking"] is False
        assert body["max_completion_tokens"] == 64 and "max_tokens" not in body
    else:
        assert body["model"] == "deepseek-flash" and body["thinking"] == {
            "type": "disabled"
        }
        assert body["max_tokens"] == 64 and "enable_thinking" not in body
    m = config(client, mid)
    assert m["probe_status"] == "done" and m["probe_tokens"] == 29
    assert m["probed_at"] and m["probe_ms"] >= 0
    assert save(client, mid, max_tokens=16384).is_success
    assert config(client, mid)["probe_status"] == "done"
    assert save(client, mid, key=KEYS[mid] + "-replaced").is_success
    assert config(client, mid)["probe_status"] is None
    assert save(client, mid, clear_key=True).is_success
    assert not config(client, mid)["has_key"]
    assert config(client, DEEP if mid == QWEN else QWEN)["has_key"]


@pytest.mark.parametrize("mid", [QWEN, DEEP])
@pytest.mark.parametrize("thinking", [False, True])
def test_provider_parameters(client, provider, mid, thinking):
    requests, _ = provider
    assert save(client, mid, key=KEYS[mid], thinking=thinking).is_success
    assert models.invoke(mid, "测试", "模拟输入") == "21"
    body = json.loads(requests[0].content)
    assert body["messages"][1]["content"] == "模拟输入"
    if mid == QWEN:
        assert (
            body["max_completion_tokens"] == 8192
            and body["enable_thinking"] is thinking
        )
        assert body.get("thinking_budget") == (6144 if thinking else None)
    else:
        assert body["max_tokens"] == 8192
        assert body["thinking"]["type"] == ("enabled" if thinking else "disabled")
        assert ("temperature" in body) != thinking
    assert config(client, mid)["probe_status"] is None


@pytest.mark.parametrize(
    "case", [401, 429, 503, "timeout", "length", "empty", "redirect"]
)
def test_connection_fails_closed(client, provider, case):
    requests, response = provider
    assert save(client, DEEP, key=KEYS[DEEP]).is_success
    if case == "length":
        response["body"]["choices"][0]["finish_reason"] = "length"
    elif case == "empty":
        response["body"]["choices"][0]["message"]["content"] = None
    else:
        response["status"] = 307 if case == "redirect" else case
        response["body"] = {"error": KEYS[DEEP]}
    res = probe(client, DEEP)
    assert len(requests) == 1
    assert res.status_code == (504 if case == "timeout" else 502)
    assert KEYS[DEEP] not in res.text and "不得返回思考文本" not in res.text
    assert config(client, DEEP)["probe_status"] == (
        "timeout" if case == "timeout" else "failed"
    )
