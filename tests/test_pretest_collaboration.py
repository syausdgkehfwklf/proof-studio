"""Controlled v1 dispatch in a throwaway cluster. No platform initialization or network models."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from time import monotonic

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

from backend import collaboration as center, db, main, models
from backend.pretest import registry
from backend.pretest.contracts import Rejected
from backend.pretest.registry import AGENT, GUIDE, STUB
from backend.pretest.repository import uid
from evaluation.pretest_2211 import Simulation, provision_lab
from pretest_database import private_pg as private_pg


@pytest.fixture(scope="module")
def lab(private_pg):
    assert provision_lab(private_pg) == [AGENT, GUIDE]

    @contextmanager
    def connect():
        with private_pg() as con:
            con.execute("SET LOCAL search_path TO pretest_lab, public")
            yield con

    return connect


@pytest.fixture(autouse=True)
def isolation(monkeypatch, lab):
    def forbidden(*args, **kwargs):
        pytest.fail("不应启动工作库、通用模型或共享知识库")

    monkeypatch.setattr(db, "connect", lab)
    for name in ("init", "start", "secret"):
        monkeypatch.setattr(db, name, forbidden)
    monkeypatch.setattr(models, "local_chat", forbidden)
    monkeypatch.setattr(models, "remote_chat", forbidden)
    monkeypatch.setattr(center.library, "search", forbidden)


def test_registered_in_isolated_v1(lab):
    with lab() as con:
        assert registry.register(con) == []
        rows = con.execute("SELECT * FROM agents WHERE id=ANY(%s) ORDER BY id", ([AGENT, GUIDE],)).fetchall()
        assert {r["id"] for r in rows} == {AGENT, GUIDE}
        for r in rows:
            assert r["model_id"] == STUB and not r["memory"] and not r["kb"]
            assert all(r[k] == v for k, v in registry.spec(r["id"]).items())
        assert not con.execute("SELECT to_regnamespace('teaching') AS production").fetchone()["production"]
        assert len(con.execute("SELECT * FROM agent_history WHERE revision=1 AND agent_id=ANY(%s)",
                               ([AGENT, GUIDE],)).fetchall()) == 2
    with pytest.raises(HTTPException):
        models.invoke(STUB, "模拟", "禁止模型调用")
    with pytest.raises(HTTPException):
        main.save_model(main.ModelSpec(name="test", provider="compatible", model="test"), STUB)


def test_untrusted_tasks_never_reach_controlled_routes(lab):
    for who, path in [(AGENT, []), (GUIDE, []), ("relay", [AGENT]), ("relay", ["x", GUIDE])]:
        task = center.Task(task_id=uid(), receiver=who, input="不允许入库",
                           task_type="collaborate", route=path)
        with pytest.raises(HTTPException) as error:
            center.run(task)
        assert error.value.status_code == 403
        assert not db.one("SELECT task_id FROM tasks WHERE task_id=%s", (task.task_id,))
    for who in (AGENT, GUIDE):
        with pytest.raises(ValidationError):
            center.AgentSpec(**registry.spec(who))
        spec = center.AgentSpec(name="测试", prompt="测试", capability="模拟", model_id="other")
        with pytest.raises(HTTPException):
            main.save_agent(spec, who)
        with pytest.raises(HTTPException):
            main.create_agent(spec.model_copy(update={"delegates": [who]}))
        with pytest.raises(HTTPException):
            main.create_agent(spec.model_copy(update={"model_id": STUB}))


def check_trace(case):
    rows = db.all_rows("SELECT * FROM tasks WHERE receiver=ANY(%s)", ([AGENT, GUIDE],))
    assert rows
    for row in rows:
        assert row["task_type"] == "collaborate" and row["parent_task_id"] is None
        assert row["student_id"] is None and row["context"] == {"topic": "", "student_id": None}
        assert row["citations"] == [] and row["revision"] >= 1
        ref = json.loads(row["input"])
        assert set(ref) == {"v", "kind", "message_id"} and ref["kind"] == "ref"
        assert ref["v"] == "pretest/1"
        if row["status"] == "done":
            receipt = json.loads(row["result"])
            assert set(receipt) == {"v", "kind", "message_id", "status"}
            assert receipt["kind"] == "receipt" and receipt["message_id"] == ref["message_id"]
            assert receipt["status"] in {"review", "waiting", "applied", "closed"}
        else:
            assert not row["result"]
    for secret in (case.student.actor, case.scope.scope_id, case.teacher.actor, "教师审阅专用",
                   "原始草稿", "校报", "evidence_id", "score", "basis", "answer", "activity_id"):
        assert secret not in str(rows)
    for table in ("interactions", "model_calls", "evaluations"):
        assert not db.all_rows("SELECT * FROM " + table)
    return rows


@pytest.mark.parametrize("sample,activity,question", [
    ("A03", "grouping", "first-difference"),
    ("A02", "condition-cards", "first-list"),
    ("A04", "factor-tree", "first-product"),
    ("A18", "challenge", "first-challenge"),
    ("A08", "explain", "first-general"),
])
def test_same_score_dispatch(lab, sample, activity, question):
    case = Simulation(lab, sample)
    result = case.approve()
    service, hub = case.service, case.hub
    assert service.student(case.student)["view"] is None
    with pytest.raises(Rejected):
        hub.guide(case.guide)
    receipt = hub.deliver(case.guide, result["ref"])
    assert receipt["status"] == "applied"
    message = hub.guide(case.guide)["message"]
    assert (message["activity_id"], message["question_ref"]) == (activity, question)
    view = service.student(case.student)["view"]
    assert view["display"] == "first_question" and "basis" not in view
    assert len(case.script.calls) == 1 and service.teacher_record(case.teacher)["state"]["score"] == 76
    rows = check_trace(case)
    assert any(row["sender"] == AGENT and row["receiver"] == GUIDE
               and json.loads(row["input"]) == result["ref"] for row in rows)
    assert any(row["sender"] == "platform" and row["receiver"] == AGENT for row in rows)


@pytest.mark.parametrize("probe,outcome", [("P01", "resume"), ("P02", "support"), ("P05", "uncertain")])
def test_short_roundtrip(lab, probe, outcome):
    case = Simulation(lab, probe=probe)
    hub, guide = case.hub, case.guide
    case.begin()
    data, operation = case.question(), uid()
    waiting = hub.request_probe(guide, operation, data)
    assert waiting["status"] == "waiting" and hub.request_probe(guide, operation, data) == waiting
    with pytest.raises(Rejected):
        hub.request_probe(guide, operation, {**data, "issue_id": uid()})
    with pytest.raises(Rejected):
        hub.deliver(guide, dict(v="pretest/1", kind="ref", message_id=waiting["message_id"]))
    assert case.service.student(case.student)["view"]["display"] == "probe"
    task = case.answer_short()
    assert hub.request_probe(guide, operation, data)["status"] == "review"
    release = case.approve(task)
    assert hub.deliver(guide, release["ref"])["status"] == "applied"
    resumed = hub.guide(guide)
    assert resumed["message"]["next"] == outcome
    assert resumed["snapshot"] == data["snapshot"]
    assert hub.request_probe(guide, operation, data)["status"] == "closed"
    assert case.service.teacher_record(case.teacher)["state"]["score"] == 76
    assert len(case.script.calls) == (1 if probe == "P05" else 2)
    rows = check_trace(case)
    req = [r for r in rows if json.loads(r["input"])["message_id"] == waiting["message_id"]]
    assert len(req) == 1 and req[0]["sender"] == GUIDE and req[0]["receiver"] == AGENT


def test_scoped_replay_and_corrected_decisions(lab):
    case, other = Simulation(lab), Simulation(lab)
    decision = case.approve()
    hub, ref = case.hub, decision["ref"]
    assert hub.diagnose(case.teacher, case.task)["status"] == "review"
    assert len(case.script.calls) == 1
    hub.deliver(case.guide, ref)
    wrong_version = case.scope.model_copy(update={"rubric_revision": "new"})
    for invalid in (case.student, case.teacher, other.guide,
                    case.guide.model_copy(update={"actor": "other-guide"}),
                    case.guide.model_copy(update={"scope": wrong_version})):
        with pytest.raises(Rejected):
            hub.deliver(invalid, ref)
    with pytest.raises(ValidationError):
        hub.deliver(case.guide, {**ref, "findings": [], "learner_ref": other.student.actor})
    with pytest.raises(Rejected):
        hub.diagnose(case.student, case.task)
    current = case.service.teacher_record(case.teacher)["state"]["task"]
    update = case.service.review(case.teacher, uid(), dict(
        source_ref=current["source"], prior_review_id=decision["review_id"], action="correct",
        revision_note="教师改问未说明的步骤。", basis="复核名单问题。",
        changes={"2": dict(conclusion="partial", reason="partial", issues=["gap"],
                           basis="需要补充选择依据。")}))
    assert hub.deliver(case.guide, ref)["status"] == "closed"
    hub.deliver(case.guide, update["ref"])
    assert hub.guide(case.guide)["message"]["question_ref"] == "first-gap"
    case.service.control(case.teacher, uid(), "pause", "教师暂停")
    with pytest.raises(Rejected):
        hub.deliver(case.guide, update["ref"])
    case.service.control(case.teacher, uid(), "revoke", "课程撤回")
    with pytest.raises(Rejected):
        hub.deliver(case.guide, ref)
    with pytest.raises(Rejected):
        hub.guide(case.guide)
    check_trace(case)


def test_registration_grants_and_toggle_survive_reinstall(lab):
    c = Simulation(lab)
    decision = c.approve()
    with lab() as con:
        registry.set_enabled(con, GUIDE, False)
        assert registry.register(con) == []
    try:
        with pytest.raises(Rejected):
            c.hub.deliver(c.guide, decision["ref"])
        assert c.service.student(c.student)["view"] is None
        assert not db.one("SELECT enabled FROM agents WHERE id=%s", (GUIDE,))["enabled"]
    finally:
        with lab() as con:
            registry.set_enabled(con, GUIDE, True)
    c.hub.deliver(c.guide, decision["ref"])
    versions = main.versions(GUIDE)
    assert [r["config"]["enabled"] for r in versions[:3]] == [True, False, True]
    with lab() as con:
        con.execute("UPDATE agents SET delegates='{}' WHERE id=%s", (AGENT,))
    try:
        with pytest.raises(Rejected):
            c.hub.deliver(c.guide, decision["ref"])
        with pytest.raises(Rejected), lab() as con:
            registry.register(con)
    finally:
        with lab() as con:
            con.execute("UPDATE agents SET delegates=%s WHERE id=%s", ([GUIDE], AGENT))


def test_simultaneous_handoffs_are_applied_once(lab):
    c = Simulation(lab)
    ref = c.approve()["ref"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(lambda _: c.hub.deliver(c.guide, ref), range(2)))
    assert receipts[0] == receipts[1] and receipts[0]["status"] == "applied"
    assert len([r for r in check_trace(c) if json.loads(r["input"]) == ref]) == 1
    history = c.service.teacher_record(c.teacher)["records"]
    assert sum(r["category"] == "application" for r in history) == 1


def test_timeout_before_commit_and_lost_ack(lab):
    # First call enters before its deadline. Second call expires after application
    # but before commit. No wait or wall-clock race is necessary.
    c = Simulation(lab)
    ref = c.approve()["ref"]
    stamps = iter((10.0, 12.0))
    timed = center.PretestHub(lab, clock=lambda: next(stamps))
    with pytest.raises(HTTPException) as error:
        timed.deliver(c.guide, ref, deadline=11.0)
    assert error.value.status_code == 504
    assert c.service.student(c.student)["view"] is None
    assert not any(json.loads(r["input"]) == ref for r in check_trace(c))
    c.hub.deliver(c.guide, ref)  # simulated lost acknowledgement
    after_restart = center.PretestHub(lab)
    assert after_restart.deliver(c.guide, ref)["status"] == "applied"
    assert after_restart.guide(c.guide)["message"]["activity_id"] == "condition-cards"
    assert len([r for r in check_trace(c) if json.loads(r["input"]) == ref]) == 1


def test_late_simulator_falls_back_to_manual_without_resending(lab):
    now = [0.0]
    c = Simulation(lab, clock=lambda: now[0])

    def delayed(system, packet):
        now[0] = 12.0
        return c.script(system, packet)

    c.service.model = delayed
    with pytest.raises(HTTPException) as error:
        c.hub.diagnose(c.teacher, c.task, deadline=10.0)
    assert error.value.status_code == 504
    assert len(c.script.calls) == 1
    with pytest.raises(Rejected):
        c.hub.diagnose(c.teacher, c.task)
    result = c.hub.diagnose(c.teacher, c.task, attempt=1)
    assert result["status"] == "review" and len(c.script.calls) == 1
    private = c.service.teacher_record(c.teacher)
    draft = next(r["body"] for r in private["records"] if r["category"] == "diagnosis")
    assert draft["draft"] is None and draft["status"] == "unavailable"
    assert c.service.student(c.student)["view"] is None
    rows = [r for r in check_trace(c) if json.loads(r["input"])["message_id"] == result["message_id"]]
    assert sorted(r["status"] for r in rows) == ["done", "failed"]


def test_pause_and_abandon_short_result(lab):
    c = Simulation(lab)
    c.begin()
    start = c.question()
    c.hub.request_probe(c.guide, uid(), start)
    decision = c.approve(c.answer_short())
    c.service.control(c.teacher, uid(), "return", "已继续原活动")
    assert c.hub.deliver(c.guide, decision["ref"])["status"] == "closed"
    latest = c.hub.guide(c.guide)
    assert latest["snapshot"] == start["snapshot"] and latest["message"]["kind"] == "handoff"
    c.service.control(c.student, uid(), "skip", "自主进入后测")
    with pytest.raises(Rejected):
        c.hub.deliver(c.guide, decision["ref"])


def test_ordinary_dispatch_still_works_and_cannot_delegate_to_pretest(lab, monkeypatch):
    with lab() as con:
        con.execute("INSERT INTO models(id,name,provider,model) VALUES('demo','测试通道','local','test')")
    sender = main.create_agent(center.AgentSpec(name="通用协作模拟", capability="普通任务",
                                                prompt="转交", model_id="demo"))["id"]
    monkeypatch.setattr(models, "invoke", lambda *args, **kwargs: "普通模拟回复")
    task = center.Task(task_id=uid(), receiver=sender, task_type="debug", input="测试普通请求")
    assert main.execute(task)["result"] == "普通模拟回复"
    with lab() as con:
        con.execute("UPDATE agents SET delegates=%s WHERE id=%s", ([GUIDE, sender], sender))
    monkeypatch.setattr(models, "invoke", lambda *args, **kwargs: json.dumps(
        {"delegate": GUIDE, "input": "通用模型无权发起"}))
    with pytest.raises(HTTPException) as error:
        main.execute(task.model_copy(update={"task_id": uid(), "task_type": "collaborate"}))
    assert error.value.status_code == 403
    assert not db.one("SELECT task_id FROM tasks WHERE sender=%s AND receiver=%s", (sender, GUIDE))
