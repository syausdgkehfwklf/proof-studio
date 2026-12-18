import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO

from pptx import Presentation

from backend import db, models, sample


def task(name, **args):
    return (
        dict(
            task_id=name,
            receiver="relay",
            task_type="collaborate",
            input="为什么素数有无穷多个？",
            route=["lookup"],
        )
        | args
    )


def new_agent(client, name, **kwargs):
    r = client.post(
        "/api/agents",
        json=dict(name=name, capability="测试", model_id="qwen", prompt="测试角色")
        | kwargs,
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health_and_access(client):
    assert client.get("/api/health").json()["vector"]
    assert (
        client.get(
            "/api/state", headers={"authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/state", headers={"origin": "https://other.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.get("/api/state", headers={"host": "other.invalid"}).status_code == 400
    )


def test_library(client):
    sample.seed()

    def hits(q):
        return client.post("/api/search", json={"input": q}).json()["hits"]

    assert hits("为什么素数有无穷多个")[0]["page"] == 15
    assert not hits("海洋气象和台风天气预报")
    data = {
        "file": ("test.txt", "紫色蓝莓配方，第一条。\f杏子果酱。2³ = 8，p₁。".encode())
    }
    r = client.post("/api/sources", files=data)
    sid = r.json()["id"]
    assert r.json()["parts"] == 2
    assert client.post("/api/sources", files=data).status_code == 409
    assert (
        client.post(
            "/api/sources", files={"file": ("test.txt", b" ")}, data={"replace": sid}
        ).status_code
        == 422
    )
    assert len(client.get("/api/sources/" + sid).json()) == 2
    assert "2³ = 8，p₁" in client.get("/api/sources/" + sid).json()[1]["body"]
    assert (
        client.post(
            "/api/sources",
            files={"file": ("test.txt", "使用红色苹果。".encode())},
            data={"first": "33", "replace": sid},
        ).json()["parts"]
        == 1
    )
    assert hits("红色苹果")[0]["page"] == 33
    assert hits("红色苹果")[0]["revision"] == 2
    assert client.delete("/api/sources/" + sid).status_code == 200
    assert not client.get("/api/sources/" + sid).json()


def test_documents(client):
    doc = Presentation()
    slide = doc.slides.add_slide(doc.slide_layouts[0])
    slide.shapes.title.text = "自编检索测试"
    buf = BytesIO()
    doc.save(buf)
    assert (
        client.post(
            "/api/sources", files={"file": ("课件.pptx", buf.getvalue())}
        ).json()["parts"]
        == 1
    )
    assert (
        client.post(
            "/api/sources", files={"file": ("损坏.pdf", b"not pdf")}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/sources", files={"file": ("无效.exe", b"invalid")}
        ).status_code
        == 415
    )


def test_wrong_format_and_permissions(client):
    for data in (
        task("bad", sender="lookup"),
        task("bad", parent_task_id="hack"),
        task("bad", task_type="other"),
        task("bad", route=["relay"] * 5),
        task("no", context={"student_id": "x", "admin": True}),
    ):
        assert client.post("/api/tasks", json=data).status_code == 422
    assert (
        client.post("/api/tasks", json=task("missing", receiver="gone")).status_code
        == 404
    )
    assert (
        client.post(
            "/api/tasks", json=task("wrong", receiver="lookup", route=["relay"])
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/tasks", json=task("unknown", context={"student_id": "bad"})
        ).status_code
        == 404
    )
    key = new_agent(client, "已停用", enabled=False)
    assert (
        client.post(
            "/api/tasks", json=task("disabled", receiver=key, route=[])
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/agents",
            json={
                "prompt": "hello",
                "name": "x",
                "capability": "a",
                "model_id": "qwen",
                "kb": ["kb1", "kb2"],
            },
        ).status_code
        == 422
    )


def test_dynamic_and_loop(client, monkeypatch):
    a = new_agent(client, "A")
    b = new_agent(client, "B", delegates=[a])

    def allow():
        return client.put(
            "/api/agents/" + a,
            json=dict(
                name="A",
                capability="提问",
                model_id="qwen",
                prompt="test",
                delegates=[b],
            ),
        )

    assert allow().status_code == 200
    assert len(client.get("/api/agents/" + a + "/versions").json()) == 2
    r = client.post("/api/tasks", json=task("loop", receiver=a, route=[b, a]))
    assert r.status_code == 409
    assert all(t["status"] == "failed" for t in client.get("/api/tasks/loop").json())
    other = new_agent(client, "接收")
    entry = new_agent(client, "自动转交", delegates=[other])
    answers = iter([json.dumps({"delegate": other, "input": "测试"}), "收到", "结论"])
    monkeypatch.setattr(models, "invoke", lambda *args, **kwargs: next(answers))
    assert (
        client.post(
            "/api/tasks", json=task("dynamic", route=[], receiver=entry)
        ).json()["result"]
        == "结论"
    )
    assert len(client.get("/api/tasks/dynamic").json()) == 2


def test_real_qwen(client):
    probe = client.post("/api/models/qwen/test", json={"input": "13加8等于多少？"})
    assert probe.status_code == 200 and probe.json()["answer"]
    sample.seed()
    res = client.post("/api/tasks", json=task("real"))
    assert res.status_code == 200 and res.json()["result"]
    parent, child = client.get("/api/tasks/real").json()
    assert parent["status"] == child["status"] == "done"
    assert (
        child["parent_task_id"] == parent["task_id"]
        and child["citations"][0]["page"] == 15
    )
    assert child["sender"] == "relay" and child["receiver"] == "lookup"
    assert child["result"] == parent["result"]
    assert child["result"].split("\n", 1)[1] in child["citations"][0]["body"]
    res = client.post(
        "/api/tasks", json=task("unrelated", input="海洋气象和台风天气预报")
    )
    assert "未找到可靠" in res.json()["result"]


def test_isolation_and_idempotency(client, monkeypatch):
    monkeypatch.setattr(models, "invoke", lambda *args, **kwargs: "交互")
    cid = client.post("/api/courses", json={"title": "隔离检测"}).json()["id"]
    a, b = [
        client.post("/api/students", json=dict(alias=n, course_id=cid)).json()
        for n in ["S01", "S02"]
    ]
    t = task("isolation", context={"student_id": a["id"]})
    assert client.post("/api/tasks", json=t).json()["status"] == "done"
    assert client.post("/api/tasks", json=t).json()["status"] == "done"
    assert client.post("/api/tasks", json=t | {"input": "different"}).status_code == 409
    score = {"task_id": "isolation", "score": 89, "feedback": "测试记录"}
    assert client.post("/api/evaluations", json=score).status_code == 200
    assert client.post("/api/evaluations", json=score).status_code == 200
    assert (
        client.post("/api/evaluations", json=score | {"score": 90}).status_code == 409
    )
    auth = {"authorization": "Bearer " + a["access_token"]}
    result = client.get("/api/student/" + a["id"] + "/records", headers=auth).json()
    assert len(result["interactions"]) == 2 and len(result["evaluations"]) == 1
    assert (
        client.get("/api/student/" + b["id"] + "/records", headers=auth).status_code
        == 403
    )
    assert client.get("/api/state", headers=auth).status_code == 401
    assert not client.get("/api/students/" + b["id"] + "/records").json()[
        "interactions"
    ]


def test_concurrent_duplicate(client, monkeypatch):
    calls = []

    def answer(*args, **kwargs):
        calls.append(1)
        time.sleep(0.2)
        return "ok"

    monkeypatch.setattr(models, "invoke", answer)

    def worker(_):
        return client.post(
            "/api/tasks", json=task("concurrent", route=[], task_type="debug")
        )

    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(worker, range(4)))
    assert all(r.status_code == 200 for r in responses)
    assert len(calls) == 1


def test_compatible_and_retry(client, monkeypatch):
    requests = []
    secret = "unit-fixture-only"

    class Service(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            requests.append((body["model"], self.headers["Authorization"]))
            self.send_response(503 if body["model"] == "skip" else 200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"choices": [{"message": {"content": "ok " + secret}}]}
                ).encode()
            )

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        spec = dict(
            provider="compatible",
            endpoint=f"http://127.0.0.1:{srv.server_port}/v1",
            key=secret,
            model="chat",
            name="兼容接口",
        )
        for bad in (
            {"model": "gpt-4"},
            {"endpoint": "http://outside.invalid"},
            {"temperature": 10},
        ):
            r = client.post("/api/models", json=spec | bad)
            assert r.status_code == 422 and secret not in r.text
        key = client.post("/api/models", json=spec).json()["id"]
        fallback = client.post(
            "/api/models", json=spec | dict(model="skip", name="失败重试", fallback=key)
        ).json()["id"]
        role = new_agent(client, "远程调用", model_id=fallback)
        r = client.post("/api/tasks", json=task("transient", receiver=role, route=[]))
        assert r.json()["result"].startswith("ok") and secret not in r.text
        assert [x[0] for x in requests] == ["skip", "skip", "chat"]
        assert requests[0][1] == "Bearer " + secret
        assert secret not in client.get("/api/state").text
        assert (
            db.one("SELECT key_cipher FROM models WHERE id=%s", (key,))["key_cipher"]
            != secret
        )
        monkeypatch.setattr(
            models, "remote_chat", lambda *a: (_ for _ in ()).throw(TimeoutError())
        )
        assert (
            client.post(
                "/api/tasks", json=task("timeout", receiver=role, route=[])
            ).status_code
            == 504
        )
    finally:
        srv.shutdown()
        srv.server_close()
