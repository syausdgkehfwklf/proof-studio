import json
from functools import partial

import httpx
import pytest

from backend import models, official
from evaluation import compare


@pytest.mark.parametrize("failure", [None, "timeout", "length", "401"])
def test_single_attempt_and_safe_log(tmp_path, monkeypatch, failure):
    key = "sk-local-transport-test"
    seen = []

    def fake_request(request):
        seen.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("test")
        if failure == "401":
            return httpx.Response(401, json={"error": key})
        return httpx.Response(
            200,
            json={
                "model": "qwen4-max",
                "choices": [
                    {
                        "message": {
                            "content": "答案" + key,
                            "reasoning_content": "hidden_text",
                        },
                        "finish_reason": failure or "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "total_tokens": 110,
                    "completion_tokens_details": {"reasoning_tokens": 4},
                    "prompt_tokens_details": {"cached_tokens": 3},
                },
            },
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        partial(httpx.Client, transport=httpx.MockTransport(fake_request)),
    )
    m = vars(official.PROFILES[compare.MIDS[0]]) | {
        "id": compare.MIDS[0],
        "thinking": True,
        "max_tokens": 8192,
        "key_cipher": models.cipher().encrypt(key.encode()).decode(),
    }
    for _ in range(2):
        compare.run_one(compare.CASES[0], m, tmp_path, tmp_path)
    assert len(seen) == 1
    data = json.loads(seen[0].content)
    assert data["messages"] == [
        {"role": "system", "content": compare.SYSTEM},
        {"role": "user", "content": compare.CASES[0].prompt},
    ]
    assert data["enable_thinking"] and data["max_completion_tokens"] == 8192
    raw = next(tmp_path.glob("*.json")).read_text("utf8")
    assert key not in raw and "hidden_text" not in raw
    row = json.loads(raw)
    assert (
        row["status"]
        == {
            None: "done",
            "401": "http_401",
            "timeout": "timeout",
            "length": "incomplete",
        }[failure]
    )
    if failure in (None, "length"):
        assert row["metrics"]["cached"] == 3 and row["metrics"]["reasoning"] == 4
    assert ("answer" in row) == (failure is None)


def test_dry_schedule(tmp_path, monkeypatch):
    requests = []

    def call(config, system, prompt, deadline, *, metrics):
        requests.append((config["id"], system, prompt))
        return "模拟", 1

    monkeypatch.setattr(compare, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(compare, "GUARDS", tmp_path / "guards")
    monkeypatch.setattr(
        compare,
        "settings",
        lambda: {
            mid: vars(official.PROFILES[mid])
            | {"id": mid, "thinking": True, "max_tokens": 8192}
            for mid in compare.MIDS
        },
    )
    monkeypatch.setattr(models, "remote_chat", call)
    compare.execute()
    compare.execute()
    assert len(requests) == len(set(requests)) == 12
    assert set(requests) == {
        (mid, compare.SYSTEM, c.prompt) for c in compare.CASES for mid in compare.MIDS
    }
    for path in compare.RESULTS.glob("*.json"):
        row = json.loads(path.read_text("utf8"))
        options = row["options"]
        if row["profile"] == "deepseek-official":
            assert (
                options["thinking"]["type"] == "enabled"
                and options["max_tokens"] == 8192
            )
