"""Step 2.1.13. Local Postgres, isolated tenant, deterministic HTTP transport only."""

import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from backend import collaboration, course_pilot, db, main, models
from backend.course_store import Edition, Entry, Page, import_edition, review
from backend.proof import checks, providers, sources, store
from backend.proof import contracts as wire
from backend.proof.contracts import AGENT, BACKUP, PRIMARY, Binding, Packet, Work
from evaluation import proof_collaboration as handoff

DATA = json.loads((db.ROOT / "docs/math-proof/examples.json").read_text("utf8"))
TEACHER = store.Access("proof-reviewer", "math", "review", "review")
GUIDE = replace(TEACHER, audience="guide", stage="guided")
PREPARE = replace(TEACHER, audience="proof", stage="prepare")
TOPIC = DATA["W2_binding"]["topic"]


def uid():
    return uuid.uuid4().hex


def fixture_book(material="chapter-01", hint=None):
    quotes = [
        "反设列出全部素数。",
        "构造整数 N。",
        "q 在列表中。",
        "q 整除原列表的乘积。",
        "q 整除 N。",
    ]
    page = Page(15, "第 15 页", "\n".join(quotes))
    nodes = []
    for code, text, prior in zip(
        "ABEFG", quotes, ["", "A", "A", "BE", "B"], strict=True
    ):
        start = page.raw.index(text)
        nodes.append(
            Entry(
                code,
                TOPIC,
                "证明步骤",
                text,
                text,
                (page.fragment(code, start, start + len(text)),),
                prior=tuple(prior),
                formulas={"F": ("q∣P",), "G": ("q∣N",)}.get(code, ()),
                hints=(hint or DATA["G_allowed"]["hint"], "先回想素因子的定义。")
                if code == "F"
                else (),
            )
        )
    return Edition(
        "math",
        material,
        "隔离演练",
        db.fingerprint(page.raw),
        {"type": "教师原始内容"},
        (page,),
        tuple(nodes),
    )


def publish(book):
    version = import_edition(book)["version"]
    review(
        version,
        "verify",
        codes=[n.code for n in book.entries],
        note="隔离演练",
        allow_hints=True,
    )
    review(version, "publish", note="仅限测试库")
    return version


@pytest.fixture(scope="module")
def version(client):
    assert db.SCHEMA.startswith("test_")
    role = collaboration.agent(AGENT)
    assert role["model_id"] == PRIMARY and role["output_mode"] == "proof"
    assert role["kb"] and not role["memory"] and not role["delegates"]
    with db.connect() as con:
        con.execute("INSERT INTO courses(id,title) VALUES('math','隔离演练')")
    return publish(fixture_book())


@pytest.fixture
def provider(version, monkeypatch):
    vault = Fernet(Fernet.generate_key())
    monkeypatch.setattr(models, "cipher", lambda: vault)
    with db.connect() as con:
        con.execute(
            """UPDATE models SET key_cipher=%s,max_tokens=12000 WHERE id=ANY(%s)""",
            (vault.encrypt(b"sk-synthetic-test-only").decode(), [PRIMARY, BACKUP]),
        )
    calls = []
    replies = []

    def mock(request):
        obj = json.loads(request.content)
        calls.append(obj)
        assert request.method == "POST"
        assert replies, "unplanned model call"
        answer = replies.pop(0)
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, text="internal-should-never-appear")
        if isinstance(answer, httpx.Response):
            return answer
        finish = "stop"
        if isinstance(answer, tuple):
            answer, finish = answer
        if not isinstance(answer, str):
            answer = json.dumps(answer, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": answer,
                            "reasoning_content": "private-debug",
                        },
                        "finish_reason": finish,
                    }
                ],
                "usage": {"total_tokens": 123},
            },
        )

    monkeypatch.setattr(
        httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(mock))
    )
    monkeypatch.setattr(
        models, "invoke", lambda *a, **kw: pytest.fail("generic retry path")
    )
    monkeypatch.setattr(
        collaboration.library, "search", lambda *a: pytest.fail("loose retrieval")
    )
    return calls, replies


def job(
    version,
    case="W2",
    *,
    access=TEACHER,
    work=None,
    matter=None,
    purpose="analyze",
    sender="console",
    parent=None,
    limit=2,
    **changes,
):
    values = DATA["G_binding" if purpose == "hint" else "W2_binding"].copy()
    values.update(
        request_id=uid(),
        task_id=uid(),
        matter_id=matter or uid(),
        purpose=purpose,
        version=version,
        audience=access.audience,
        stage=access.stage,
    )
    if purpose == "original":
        values.update(providers=[])
    if purpose == "supplement":
        values.update(providers=[BACKUP])
    values.update(changes)
    if not work:
        work = (
            Work()
            if purpose in ("original", "hint")
            else Work(
                packet=Packet.model_validate(DATA[case + "_packet"]),
                exercise="exercise-" + case,
                local_goal=case != "W3",
                teacher_supplement=purpose == "supplement",
            )
        )
    binding = Binding.model_validate(values)
    task = store.issue(
        binding, access, work, call_limit=limit, sender=sender, parent=parent
    )
    return task, binding, work


def run(task, access=TEACHER, **kwargs):
    return collaboration.run(task, proof_access=access, **kwargs)


def output(task, access=TEACHER, **kwargs):
    return json.loads(run(task, access, **kwargs)["result"])


def artifact(receipt, access=TEACHER):
    return store.read_artifact(receipt["artifact_id"], access)


def test_design_samples():
    types = {
        "allowed": "Hint",
        "denied": "Closed",
        "missing": "Receipt",
        "partial": "Report",
    }
    for name, data in DATA.items():
        key = name.split("_")[1]
        cls = (
            collaboration.Task
            if key == "task"
            else getattr(wire, types.get(key, key.title()))
        )
        assert cls.model_validate(data).model_dump() == data


def test_registered_role_and_offline_handoff(version, client):
    before = db.one("SELECT count(*) AS n FROM kb_snapshots")["n"]
    assert db.SCHEMA.startswith("test_")
    first = handoff.exercise()
    assert first["archive_reads_in_provider"] == 1
    assert first["nodes"] == 7 and first["pages"] == [15] and first["end"] == "n7"
    assert first["outcome"] == "review" and first["verification"] == "待核验"
    second = handoff.exercise()
    assert not second["new_registration"] and not second["archive_reads_in_provider"]
    assert first["tasks"] == second["tasks"]
    assert db.one("SELECT count(*) AS n FROM kb_snapshots")["n"] == before + 1
    state = client.get("/api/state").json()
    role = next(a for a in state["agents"] if a["id"] == AGENT)
    assert role["revision"] == 1 and role["prompt"] == providers.prompts()[0]
    assert client.get(f"/api/agents/{AGENT}/versions").json()[0]["config"] == role
    public = client.get(f"/api/tasks/{handoff.PARENT}").json()
    assert len(public) == 1 and "待教师核验" in public[0]["result"]
    assert client.get("/api/tasks/proof-2115-W4").json() == []
    assert "proof-2115-W4" not in str(state)


def test_proof_role_toggle_and_controlled_policy(version, client):
    key = f"/api/agents/{AGENT}"
    role = collaboration.AgentSpec.model_validate(
        {
            k: v
            for k, v in collaboration.agent(AGENT).items()
            if k in collaboration.AgentSpec.model_fields
        }
    ).model_dump()
    for patch in (
        {"memory": True},
        {"model_id": "qwen"},
        {"kb": False},
        {"output_mode": "text"},
        {"prompt": "随意改写"},
        {"delegates": ["lookup"]},
    ):
        assert client.put(key, json=role | patch).status_code == 403
    assert (
        client.post("/api/agents", json=role | {"name": "伪造证明角色"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/agents",
            json=role
            | {"name": "伪造授权", "output_mode": "forward", "delegates": [AGENT]},
        ).status_code
        == 403
    )
    assert client.put(key, json=role | {"enabled": False}).status_code == 200
    try:
        main.provision()
        assert not db.one("SELECT enabled FROM agents WHERE id=%s", (AGENT,))["enabled"]
        b, w, _ = handoff.materials()
        with pytest.raises(HTTPException) as err:
            collaboration.request_proof(uid(), "relay", b, TEACHER, w)
        assert err.value.status_code == 409
    finally:
        assert client.put(key, json=role).status_code == 200
    assert [v["revision"] for v in client.get(key + "/versions").json()] == [3, 2, 1]
    assert collaboration.agent("relay")["delegates"] == ["lookup", AGENT]


def test_generic_model_cannot_choose_proof(version, monkeypatch):
    def forged(*args, **kwargs):
        assert AGENT not in args[1]
        return json.dumps({"delegate": AGENT, "input": "未授权任务"})

    monkeypatch.setattr(models, "invoke", forged)
    task = collaboration.Task(
        task_id=uid(), receiver="relay", task_type="collaborate", input="测试"
    )
    with pytest.raises(HTTPException) as err:
        collaboration.run(task)
    assert err.value.status_code == 403
    assert not db.one("SELECT 1 FROM tasks WHERE parent_task_id=%s", (task.task_id,))


def test_issue_rollback_and_authorized_replay(version, provider):
    parent = uid()
    b, w, _ = handoff.materials()
    b = b.model_copy(update={"request_id": uid(), "task_id": uid(), "matter_id": uid()})
    with pytest.raises(HTTPException) as err:
        collaboration.request_proof(
            parent, "relay", b.model_copy(update={"revision": 999}), TEACHER, w
        )
    assert err.value.status_code == 403
    assert not db.one("SELECT 1 FROM tasks WHERE task_id=%s", (parent,))
    assert not db.one("SELECT 1 FROM proof_requests WHERE id=%s", (b.request_id,))
    calls, replies = provider
    replies.append(DATA["W4_draft"])
    submit = partial(
        collaboration.request_proof, parent, "relay", b, TEACHER, call_limit=1
    )
    receipt = submit(w)
    assert receipt.outcome == "review" and len(calls) == 1
    assert receipt == submit(w) and len(calls) == 1
    with pytest.raises(HTTPException) as err:
        submit(w.model_copy(update={"local_goal": False}))
    assert err.value.status_code == 409
    with pytest.raises(HTTPException):
        collaboration.request_proof(parent, "relay", b, GUIDE, w, call_limit=1)
    store.revoke(b.request_id)
    closed = submit(w)
    assert closed.outcome == "closed" and not closed.artifact_id and len(calls) == 1
    with pytest.raises(HTTPException):
        store.read_artifact(receipt.artifact_id, TEACHER)


def test_concurrent_proof_handoff(version, provider):
    calls, replies = provider
    started, release = Event(), Event()
    b, w, _ = handoff.materials()
    b = b.model_copy(update={"request_id": uid(), "task_id": uid(), "matter_id": uid()})
    submit = partial(
        collaboration.request_proof, uid(), "relay", b, TEACHER, w, call_limit=1
    )

    def delayed():
        started.set()
        assert release.wait(15)
        return DATA["W4_draft"]

    replies.append(delayed)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(submit)
        try:
            assert started.wait(15)
            with pytest.raises(HTTPException) as err:
                submit()
            assert err.value.status_code == 409
        finally:
            release.set()
        assert pending.result() == submit()
    assert len(calls) == 1


@pytest.mark.parametrize("case", ["W1", "W2", "W3", "W4"])
def test_pipeline(client, version, provider, case):
    calls, replies = provider
    replies.append(DATA[case + "_draft"])
    task, b, _ = job(version, case)
    row = run(task)
    receipt = json.loads(row["result"])
    assert row["status"] == "done" and not row["citations"] and not row["student_id"]
    assert set(receipt) == set(DATA["W2_receipt"]) and receipt["outcome"] == "review"
    assert output(task) == receipt and len(calls) == 1
    assert calls[0]["model"] == "deepseek-flash" and calls[0]["max_tokens"] == 8192
    system, user = calls[0]["messages"]
    assert (
        system["content"] == providers.prompts()[0]
        and json.loads(user["content"]) == DATA[case + "_packet"]
    )
    saved = artifact(receipt)
    report = saved["report"]
    assert report["verification"] == "待核验" and report["resume"] is None
    assert report["analyses"][0]["draft"] == DATA[case + "_draft"]
    assert report["analyses"][0]["prompt"] == "proof-prompt/4"
    assert report["analyses"][0]["checks"]["graph"] == "consistent"
    assert report["evidence"][0]["page"] is None
    graph = saved["graphs"][0]
    if case == "W3":
        assert graph["end"] == "Y" and all(
            e["role"] != "reference" for e in report["evidence"]
        )
    else:
        assert graph["predecessors"]["F"] == ["B", "E"] and graph["successors"][
            "E"
        ] == ["F"]
        assert graph["predecessors"]["E"] == ["A", "D"]
        assert any(
            x["via"] == "知识库检索内容" and x["page"] == 15 for x in report["evidence"]
        )
    if case == "W4":
        assert "余数为 2" in str(report["notes"])
    assert client.get("/api/tasks/" + b.task_id).json() == []
    state = client.get("/api/state").text
    assert receipt["artifact_id"] not in state and "private-debug" not in state
    assert not db.one("SELECT 1 FROM interactions WHERE task_id=%s", (b.task_id,))
    assert not db.one("SELECT 1 FROM evaluations WHERE task_id=%s", (b.task_id,))
    assert (
        db.one("SELECT tokens FROM model_calls WHERE task_id=%s", (b.task_id,))[
            "tokens"
        ]
        == 123
    )


def test_sources(version, provider):
    calls, _ = provider
    found = job(version, purpose="original", node="F")[0]
    receipt = output(found)
    assert receipt["outcome"] == "ready"
    evidence = artifact(receipt)["report"]["evidence"]
    assert len(evidence) == 1 and evidence[0]["text"] == "q 整除原列表的乘积。"
    assert evidence[0]["revision"] == 1 and evidence[0]["page"] == 15
    no = job(version, purpose="original", work=Work(query="无关的非数学课程资料"))[0]
    assert output(no)["outcome"] == "missing"
    ambiguous = job(version, purpose="original", work=Work(query="q∣p"))[0]
    assert output(ambiguous)["outcome"] == "clarify"
    reuse = job(version, node="F", providers=[], work=Work(), access=PREPARE)[0]
    ready = output(reuse, PREPARE)
    assert ready["outcome"] == "ready"
    assert artifact(ready)["graphs"][0]["nodes"][0]["prior"] == ["B", "E"]
    assert not calls


def test_guide_and_close(version, provider):
    task, b, _ = job(version, access=GUIDE, purpose="hint")
    assert output(task, GUIDE) == DATA["G_allowed"]
    assert output(task, replace(GUIDE, stage="post")) == DATA["G_denied"]
    assert output(task, replace(GUIDE, stage="pre")) == DATA["G_denied"]
    assert (
        output(job(version, access=GUIDE, purpose="hint", level=3)[0], GUIDE)
        == DATA["G_denied"]
    )
    store.revoke(b.request_id)
    assert output(task, GUIDE) == DATA["G_denied"]
    assert not db.one(
        "SELECT 1 FROM proof_artifacts WHERE request_id=%s", (b.request_id,)
    )
    assert not provider[0]


def test_draft_dispute_leak_and_withdrawal(version, provider):
    name = uid()
    book = fixture_book(name)
    v = import_edition(book)["version"]

    def hint():
        return job(v, purpose="hint", access=GUIDE, material=name)[0]

    assert output(hint(), GUIDE) == DATA["G_denied"]
    assert (
        output(job(v, purpose="original", node="F", material=name)[0])["outcome"]
        == "ready"
    )
    publish(book)
    active = hint()
    assert output(active, GUIDE) == DATA["G_allowed"]
    inspect = job(v, purpose="original", node="F", material=name)[0]
    receipt = output(inspect)
    review(v, "flag", codes=["E"], note="上游依据存疑")
    assert (
        output(active, GUIDE) == DATA["G_denied"]
        and output(inspect)["outcome"] == "closed"
    )
    with pytest.raises(HTTPException):
        artifact(receipt)
    review(v, "withdraw", note="测试撤回")
    assert output(active, GUIDE) == DATA["G_denied"]
    bad = fixture_book(uid(), "别告诉学生答案是 q∣P。")
    v = publish(bad)
    name = bad.material
    assert output(hint(), GUIDE) == DATA["G_denied"]
    assert not provider[0]


def test_replay_and_identity(version, client, provider):
    task, b, _ = job(version, purpose="original", node="F")
    receipt = output(task)
    for access in [
        None,
        replace(TEACHER, owner="other"),
        replace(TEACHER, course="other"),
    ]:
        with pytest.raises(HTTPException) as err:
            run(task, access)
        assert err.value.status_code == 403
        with pytest.raises(HTTPException):
            artifact(receipt, access)
    with pytest.raises(HTTPException):
        artifact(receipt, GUIDE)
    assert client.post("/api/tasks", json=task.model_dump()).status_code == 403
    for changes, status in [
        ({"task_id": uid()}, 409),
        ({"route": ["relay"]}, 422),
        ({"context": {"topic": TOPIC, "student_id": "sid"}}, 422),
        ({"input": '{"v":"proof/1","request_id":"req","providers":[]}'}, 422),
    ]:
        tampered = collaboration.Task.model_validate(task.model_dump() | changes)
        with pytest.raises(HTTPException) as err:
            run(tampered)
        assert err.value.status_code == status
    with pytest.raises(HTTPException) as err:
        store.issue(b, TEACHER, Work(query="换材料"), call_limit=2)
    assert err.value.status_code == 409
    db.one(
        "UPDATE proof_requests SET expires=now() WHERE id=%s RETURNING id",
        (b.request_id,),
    )
    assert output(task)["outcome"] == "closed"
    with pytest.raises(HTTPException):
        artifact(receipt)
    with pytest.raises(HTTPException):
        job(version, revision=99)
    with pytest.raises(HTTPException):
        job(version, material="wrong")
    assert not provider[0]


@pytest.mark.parametrize(
    "code",
    [
        502,
        503,
        "short",
        429,
        500,
        504,
        400,
        401,
        402,
        403,
        "timeout",
        "connection",
        "empty",
        "cut",
        "malformed",
    ],
)
def test_policy(version, provider, code):
    calls, replies = provider
    options = {
        "short": httpx.Response(
            429, headers={"retry-after": "3", "x-ratelimit-remaining-requests": "0"}
        ),
        "timeout": httpx.ReadTimeout("internal-should-never-appear"),
        "connection": httpx.ConnectError("internal-should-never-appear"),
        "empty": "",
        "cut": ("cut", "length"),
        "malformed": '{"kind":"binding"}',
    }
    replies.extend([options.get(code, code), DATA["W2_draft"]])
    task, b, _ = job(version)
    receipt = output(task)
    saved = artifact(receipt)["report"]
    assert "internal-should-never-appear" not in str(saved)
    if code in (502, 503, "short"):
        assert receipt["outcome"] == "review"
        assert saved["analyses"][0]["trigger"] == "temporary_failure"
        assert [c["model"] for c in calls] == ["deepseek-flash", "qwen4-max"]
        assert calls[1]["max_completion_tokens"] == 8192
        assert calls[0]["messages"] == calls[1]["messages"]
    else:
        assert (
            receipt["outcome"] == "partial"
            and len(calls) == 1
            and not saved["analyses"]
        )
        assert saved["resume"]["step"] == ("T5" if code == "malformed" else "T4")
    assert len(
        db.all_rows("SELECT status FROM proof_attempts WHERE matter=%s", (b.matter_id,))
    ) == len(calls)


@pytest.mark.parametrize("remaining", [69, 70])
def test_exact_time_budget(version, provider, remaining):
    calls, replies = provider
    task, b, _ = job(version)
    with db.connect() as con:
        g = store.bind_task(con, task, TEACHER, "console", None)
        assert store.start_task(con, task, g) is None
    s = sources.read_source(g)
    now = [time.monotonic()]
    deadline = now[0] + 100

    def fail():
        now[0] += 90 - providers.RESERVE_SECONDS - remaining
        return 503

    replies.extend([fail, DATA["W2_draft"]])
    answer = providers.request_analysis(g, s, deadline, clock=lambda: now[0])
    assert len(calls) == (2 if remaining == 70 else 1)
    assert answer.provider == (BACKUP if remaining == 70 else PRIMARY)
    db.one(
        "UPDATE tasks SET status='failed' WHERE task_id=%s RETURNING task_id",
        (b.task_id,),
    )


def test_independent_supplement_and_shared_limits(version, provider):
    calls, replies = provider
    replies.extend([DATA["W2_draft"], DATA["W2_draft"]])
    first, b, w = job(version)
    original = output(first)
    other, _, _ = job(version, purpose="supplement", matter=b.matter_id)
    result = output(other)
    assert artifact(result)["report"]["analyses"][0]["trigger"] == "teacher_request"
    assert original["artifact_id"] in str(artifact(result)["report"]["notes"])
    assert calls[1]["messages"][0]["content"].endswith(providers.prompts()[1])
    assert json.loads(calls[1]["messages"][1]["content"]) == DATA["W2_packet"]
    assert output(first) == original
    third = job(version, purpose="supplement", matter=b.matter_id)[0]
    assert output(third)["outcome"] == "partial" and len(calls) == 2
    with pytest.raises(HTTPException):
        job(version, purpose="supplement", work=w)
    with pytest.raises(HTTPException):
        job(version, case="W4", matter=b.matter_id)
    assert len(calls) == 2


def test_budget_no_provider_and_technical_takeover(version, provider):
    calls, replies = provider
    for options in ({"limit": 0}, {"providers": []}, {"providers": [BACKUP]}):
        assert output(job(version, **options)[0])["outcome"] == "partial"
    assert not calls
    replies.extend([502, 503, 503, 503])
    for options in ({"limit": 1}, {"providers": [PRIMARY]}):
        assert output(job(version, **options)[0])["outcome"] == "partial"
    assert len(calls) == 2
    task, b, _ = job(version)
    assert output(task)["outcome"] == "partial" and len(calls) == 4
    assert (
        output(job(version, purpose="supplement", matter=b.matter_id)[0])["outcome"]
        == "partial"
    )
    assert len(calls) == 4


def test_revoke_after_send_and_concurrent_replay(version, provider):
    calls, replies = provider
    task, b, _ = job(version)
    entered = Event()
    release = Event()

    def slow():
        entered.set()
        assert release.wait(15)
        return DATA["W2_draft"]

    replies.append(slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(run, task)
        assert entered.wait(15)
        try:
            assert run(task)["status"] == "running"
            store.revoke(b.request_id)
        finally:
            release.set()
        assert json.loads(pending.result()["result"])["outcome"] == "closed"
    assert len(calls) == 1 and not db.one(
        "SELECT 1 FROM proof_artifacts WHERE request_id=%s", (b.request_id,)
    )


def test_storage_failure_no_double_billing(version, provider, monkeypatch):
    calls, replies = provider
    task, b, _ = job(version)
    replies.append(DATA["W2_draft"])
    original = store.deliver

    def fail(*args):
        original(*args)
        raise RuntimeError("internal-should-never-appear")

    with monkeypatch.context() as scoped:
        scoped.setattr(store, "deliver", fail)
        with pytest.raises(HTTPException) as error:
            run(task)
        assert error.value.status_code == 500 and "internal" not in str(error.value)
    assert not db.one(
        "SELECT 1 FROM proof_artifacts WHERE request_id=%s", (b.request_id,)
    )
    assert run(task)["status"] == "failed"
    main.provision()
    assert output(job(version, matter=b.matter_id)[0])["outcome"] == "partial"
    assert len(calls) == 1


def test_parent_and_projection(version, provider, client):
    parent = uid()
    sid = uid()
    assert collaboration.agent("relay")["delegates"].count(AGENT) == 1
    with db.connect() as con:
        con.execute(
            "INSERT INTO students(id,alias,course_id,token_hash) VALUES (%s,'隔离','math',%s)",
            (sid, uid()),
        )
        con.execute(
            """INSERT INTO tasks(task_id,sender,receiver,task_type,context,input,student_id,status,
            signature,revision) VALUES (%s,'console','relay','collaborate','{}','父任务',%s,'running','test',1)""",
            (parent, sid),
        )
    task, b, _ = job(version, parent=parent, sender="relay", access=PREPARE)
    with pytest.raises(HTTPException):
        run(task, PREPARE)
    provider[1].append(DATA["W2_draft"])
    result = run(task, PREPARE, sender="relay", parent=parent)
    assert result["next_action"] == "return" and result["context"]["student_id"] is None
    assert not result["citations"] and set(json.loads(result["result"])) == set(
        DATA["W2_receipt"]
    )
    assert b.task_id not in client.get("/api/tasks/" + parent).text
    assert client.get("/api/students/" + sid + "/records").json() == {
        "interactions": [],
        "evaluations": [],
    }
    assert (
        client.post(
            "/api/evaluations",
            json={"task_id": b.task_id, "score": 90, "feedback": "测试"},
        ).status_code
        == 422
    )
    db.one(
        "UPDATE tasks SET status='done' WHERE task_id=%s RETURNING task_id", (parent,)
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "dangling",
        "cycle",
        "duplicate",
        "wrong_line",
        "quote",
        "unknown",
        "goal",
        "missing_dep",
        "scope",
        "origin",
        "downstream",
        "open",
        "same_scope",
        "arithmetic",
        "false_proof",
        "target",
    ],
)
def test_bad_draft(mutation):
    case = (
        "W4"
        if mutation in {"wrong_line", "arithmetic", "false_proof"}
        else ("W3" if mutation in {"goal", "origin", "target"} else "W2")
    )
    candidate = deepcopy(DATA[case + "_draft"])
    path = candidate["paths"][0]
    nodes = path["nodes"]
    if mutation == "dangling":
        nodes[1]["deps"] = ["absent"]
    elif mutation == "cycle":
        nodes[0]["deps"] = ["F"]
    elif mutation == "duplicate":
        nodes[2]["id"] = "B"
    elif mutation == "wrong_line":
        nodes[-1]["refs"] = ["L4"]
    elif mutation == "quote":
        nodes[0]["claim"] += "更改"
    elif mutation == "unknown":
        nodes[2]["refs"] = ["K100"]
    elif mutation == "goal":
        nodes[-1]["refs"] = ["L1"]
    elif mutation == "missing_dep":
        nodes[-2]["deps"] = ["D"]
    elif mutation == "scope":
        nodes[-2]["scope"] = []
    elif mutation == "origin":
        nodes[1]["origin"] = "大模型补全内容"
    elif mutation == "downstream":
        candidate["teaching"][0]["back"] = ["F"]
    elif mutation == "open":
        path["end"] = None
    elif mutation == "same_scope":
        nodes[-1]["closes"] = ["E"]
    elif mutation == "arithmetic":
        candidate["issues"][0]["example"]["facts"] = "3∣14。"
    elif mutation == "false_proof":
        candidate["issues"][0]["kind"] = "false"
    elif mutation == "target":
        nodes[-1]["claim"] = "n²∣3。"
    result = checks.inspect(
        wire.Draft.model_validate(candidate),
        Packet.model_validate(DATA[case + "_packet"]),
        case != "W3",
    )
    assert result.failure and not result.summary


def test_validation_boundaries():
    with pytest.raises(ValueError):
        wire.decode('{"v":"proof/1","v":"proof/2"}')
    for extra in (
        {"verification": "已人工核验"},
        {"publish": True},
        {"tools": ["write"]},
    ):
        with pytest.raises(ValueError):
            wire.Draft.model_validate(DATA["W2_draft"] | extra)
    for extra in (
        {"level": 0},
        {"stage": "post"},
        {"providers": [BACKUP]},
        {"node": None},
    ):
        with pytest.raises(ValueError):
            Binding.model_validate(DATA["G_binding"] | extra)
    with pytest.raises(ValueError):
        wire.Hint.model_validate(DATA["G_allowed"] | {"proof": "extra"})
    with pytest.raises(ValueError):
        wire.Receipt.model_validate(DATA["O_missing"] | {"artifact_id": "doc"})
    with pytest.raises(ValueError):
        Work(packet=DATA["W2_packet"], exercise="test", binding=DATA["W2_binding"])


def test_explicit_export_and_bad_graph(version, provider):
    calls, replies = provider
    w = Work(
        packet=DATA["W2_packet"],
        exercise="example",
        export_codes=["B"],
        local_goal=True,
    )
    task, _, _ = job(version, work=w, node="F")
    bad = deepcopy(DATA["W2_draft"])
    bad["paths"][0]["nodes"][3]["deps"] = ["D"]
    replies.append(bad)
    receipt = output(task)
    report = artifact(receipt)
    assert receipt["outcome"] == "partial"
    assert report["report"]["resume"]["at"] == "E"
    assert report["graphs"][0]["affected"] == ["E", "F"]
    assert set(report["graphs"][0]["successors"]) == {"A", "B", "D"}
    assert report["report"]["analyses"] == []
    facts = json.loads(calls[0]["messages"][1]["content"])["facts"]
    assert [f["text"] for f in facts if f["role"] == "reference"] == ["构造整数 N。"]
    assert len(calls) == 1


def test_counterexample_and_missing_condition(version, provider):
    calls, replies = provider
    issue = {
        "kind": "false",
        "at": "L1",
        "affected": ["L1"],
        "detail": "存在反例。",
        "repair": "请核对结论。",
        "example": {
            "facts": "3∤14。",
            "refutes": "3 整除所有偶数。",
            "limits": "该例只用于反驳全称断言。",
        },
    }
    w = Work(
        packet={
            "objective": "证明 3 整除所有偶数。",
            "focus": "检查反例。",
            "allowed_rules": [],
            "facts": [{"ref": "L1", "role": "goal", "text": "3 整除所有偶数。"}],
        },
        exercise="false-example",
    )
    replies.append(
        {"case": "statement", "paths": [], "issues": [issue], "teaching": []}
    )
    report = artifact(output(job(version, work=w)[0]))["report"]
    assert report["analyses"][0]["checks"]["math"] == "counterexample"
    missing = issue | {"kind": "missing", "example": None, "detail": "需要补充前提。"}
    replies.append(
        {"case": "statement", "paths": [], "issues": [missing], "teaching": []}
    )
    assert output(job(version, case="W3")[0])["outcome"] == "clarify"
    assert len(calls) == 2


def test_pilot_pages_are_anchored(version, provider):
    path = Path(
        os.environ.get(
            "COURSE_CHAPTER_PDF", Path.home() / "Desktop" / "第一章 基础知识.pdf"
        )
    )
    if not path.exists():
        pytest.skip("请指定试点课件以复核原页")
    book = replace(course_pilot.from_file(path), material=uid())
    v = import_edition(book)["version"]

    def original(code):
        topic = next(e.topic for e in book.entries if e.code == code)
        task, _, _ = job(
            v, purpose="original", node=code, topic=topic, material=book.material
        )
        return artifact(output(task))["report"]["evidence"]

    assert [x["page"] for x in original("linear")] == [11, 12]
    assert original("F")[0]["text"] != original("G")[0]["text"]
    guide = job(v, purpose="hint", access=GUIDE, material=book.material)[0]
    assert output(guide, GUIDE) == DATA["G_denied"]
    assert not provider[0]


def test_changed_source_replay(version, provider):
    book = fixture_book(uid())
    v = publish(book)
    task = job(v, purpose="original", node="F", material=book.material)[0]
    saved = output(task)
    assert saved["outcome"] == "ready"
    db.one("UPDATE kb_pages SET raw='变更' WHERE version=%s RETURNING page", (v,))
    assert output(task)["outcome"] == "closed"
    with pytest.raises(HTTPException):
        artifact(saved)
    assert (
        output(job(v, purpose="original", node="F", material=book.material)[0])[
            "outcome"
        ]
        == "clarify"
    )


def test_independent_exercise_and_sanitization(version, provider):
    calls, replies = provider
    replies.append(DATA["W3_draft"])
    assert output(job(version, case="W3", topic="新知识点")[0])["outcome"] == "review"
    unsafe = deepcopy(DATA["W3_packet"])
    unsafe["facts"][0]["text"] = "学号：示例。" + unsafe["facts"][0]["text"]
    task = job(version, work=Work(packet=unsafe, exercise="private"))[0]
    assert output(task)["outcome"] == "clarify"
    assert len(calls) == 1


def test_branch_assumptions():
    packet = Packet(
        objective="证明任意整数 n 的平方非负。",
        focus="分类讨论",
        allowed_rules=[],
        facts=[{"ref": "L1", "role": "goal", "text": "任意整数 n 的平方非负。"}],
    )

    def node(key, kind, claim, deps="", scope="", closes=""):
        return {
            "id": key,
            "kind": kind,
            "claim": claim,
            "why": "按整数的符号和乘法性质。",
            "refs": [],
            "origin": "大模型自主生成内容",
            "deps": list(deps),
            "scope": list(scope),
            "closes": list(closes),
        }

    nodes = [
        node("S", "split", "n≥0 或 n<0。"),
        node("A", "case", "n≥0。", "S", "A"),
        node("X", "derive", "n²≥0。", "A", "A"),
        node("B", "case", "n<0。", "S", "B"),
        node("Y", "derive", "n²≥0。", "B", "B"),
        node("Z", "join", "n²≥0。", "XY", "", "AB"),
    ]

    def inspect():
        draft = wire.Draft(
            case="statement",
            paths=[{"id": "main", "method": "分类讨论", "nodes": nodes, "end": "Z"}],
            issues=[],
            teaching=[],
        )
        return checks.inspect(draft, packet)

    assert inspect().summary.graph == "consistent"
    nodes[4].update(deps=["X", "B"], scope=["A", "B"])
    assert inspect().failure.step == "T7"
    nodes[4].update(deps=["B"], scope=["B"], claim="n²>0。")
    assert inspect().failure.step == "T7"
    nodes[4]["claim"] = "n²≥0。"
    nodes[-1].update(closes=["A"], scope=["B"])
    assert inspect().failure.step == "T7"


def test_multi_path_independence():
    draft = deepcopy(DATA["W3_draft"])
    path = deepcopy(draft["paths"][0])
    path.update(id="other", end="otherY")
    for n in path["nodes"]:
        n.update(id="other" + n["id"], deps=["other" + d for d in n["deps"]])
    draft["paths"].append(path)
    packet = Packet.model_validate(DATA["W3_packet"])
    assert len(checks.inspect(wire.Draft.model_validate(draft), packet).graphs) == 2
    path["nodes"][-1]["deps"] = ["W"]
    assert checks.inspect(wire.Draft.model_validate(draft), packet).failure.step == "T7"
