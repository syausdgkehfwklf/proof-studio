"""Local PostgreSQL and in-process simulated model only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.pretest import PretestService, chapter_one
from backend.pretest.contracts import Access, Answer, Help, Rejected, Scope, Submission
from backend.pretest.repository import initialize, uid
from pretest_database import private_pg as private_pg

DOCS = Path(__file__).resolve().parents[1] / "docs/pretest"
EX = json.loads((DOCS / "examples.json").read_text(encoding="utf8"))
CASES = json.loads((DOCS / "draft-examples.json").read_text(encoding="utf8"))


@pytest.fixture(scope="module")
def testdb(private_pg):
    initialize(private_pg)
    return private_pg


def test_separate_cluster(testdb):
    with testdb() as conn:
        assert conn.execute("SELECT current_user AS who").fetchone()["who"] == "pt_fixture"
        assert conn.execute("SELECT to_regclass('teaching.students') AS s").fetchone()["s"] is None


def setup_run(db, case="F2", plan=None):
    context = SimpleNamespace(calls=[], case=case, plan=plan or chapter_one())

    def model(system, user):
        packet = json.loads(user)
        context.calls.append((system, packet))
        key = "formal" if packet["kind"] == "formal_input" else "probe"
        return json.dumps(CASES[f"{context.case}_{key}_draft"], ensure_ascii=False)

    scope = Scope(**{**EX["B_scope"], "scope_id": uid(), "learner_ref": uid()})
    context.service = PretestService(db, model)
    context.scope = scope
    context.options = dict(teacher_id="teacher", guide_id="guide",
                           expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    context.task = context.service.open(scope, context.plan, **context.options)
    context.teacher = Access(role="teacher", actor="teacher", scope=scope)
    context.student = Access(role="student", actor=scope.learner_ref, scope=scope)
    context.guide = Access(role="guide", actor="guide", scope=scope)
    return context


def paper(ctx):
    rows = CASES[ctx.case + "_formal_input"]["items"]
    return Submission(task_id=ctx.task, answers=[
        Answer(item_id=q.item_id, text=row["answer"])
        for q, row in zip((q for q in ctx.plan.questions if q.selected), rows, strict=True)
    ])


def submit_formal(c):
    service = c.service
    service.submit(c.student, "send", paper(c))
    return service.diagnose(c.teacher, c.task)


def accept(c, report, **extra):
    return c.service.review(c.teacher, uid(), dict(source_ref=report["source_ref"], action="accept",
                                                  basis="已核对本轮原答和帮助情况。", **extra))


def begin_guide(c):
    answer = accept(c, submit_formal(c), score=80)
    assert c.service.receive(c.guide, answer["ref"])["status"] == "applied"
    return answer


def probe(c):
    current = c.service.guide(c.guide)
    return dict(handoff_id=current["handoff_id"], prior_revision=current["revision"],
                issue_id="issue-neighbor", pool="pool-grouping",
                observation=EX["G_evidence"]["excerpt"], clarification=EX["C_evidence"]["excerpt"],
                snapshot=dict(node_id="p015-4-product", activity_id="condition-cards",
                              scene='{"linked":["q|N"],"pending":["q|P"]}', draft="先保留草稿",
                              hints=["已看一次提示"], pending="说明 q∣P 的依据。"))


def bodies(c, kind):
    return [r["body"] for r in c.service.teacher_record(c.teacher)["records"] if r["category"] == kind]


@pytest.mark.parametrize("case,activity", [
    ("F1", "grouping"), ("F2", "condition-cards"), ("F3", "factor-tree"),
    ("F4", "challenge"), ("F5", "explain"),
])
def test_equal_score_different_activities(testdb, case, activity):
    c = setup_run(testdb, case)
    svc = c.service
    assert len(svc.student(c.student)["paper"]) == 8
    assert "criteria" not in str(svc.student(c.student))
    draft = submit_formal(c)
    assert draft["status"] == "ready"
    assert svc.student(c.student)["view"] is None
    assert svc.diagnose(c.teacher, c.task) == draft
    assert len(c.calls) == 1
    system, packet = c.calls[0]
    assert "本次是正式前测" in system and packet["coverage"] == "full"
    assert c.scope.learner_ref not in str(packet) and "item_id" not in str(packet)
    decision = accept(c, draft, score=80)
    assert svc.student(c.student)["view"] is None
    ref = decision["ref"]
    receipt = svc.receive(c.guide, ref)
    assert set(receipt) == {"v", "kind", "message_id", "status"}
    assert receipt["status"] == "applied" and svc.receive(c.guide, ref) == receipt
    assert len(bodies(c, "application")) == 1
    assert svc.guide(c.guide)["message"]["activity_id"] == activity
    if case == "F2":
        assert svc.student(c.student)["view"] == EX["H_student_view"]
        assert [x["item_id"] for x in svc.guide(c.guide)["message"]["findings"]] == ["2", "5"]
    assert len(bodies(c, "first_score")) == 1


@pytest.mark.parametrize("case,route", [("R", "resume"), ("D", "support"),
                                        ("T", "uncertain"), ("M", "uncertain")])
def test_probe_does_not_change_formal_or_graph(testdb, case, route):
    c = setup_run(testdb)
    svc = c.service
    begin_guide(c)
    original = svc.my_answers(c.student, c.task)
    start = probe(c)
    ref = svc.request_probe(c.guide, "ask", start)
    assert svc.request_probe(c.guide, "ask", start) == ref
    assert svc.receive(c.guide, ref)["status"] == "waiting"
    short = svc.student(c.student)
    assert short["stage"] == "guide"
    assert short["view"] == EX["Q_student_view"]
    task = short["task_id"]
    c.case = case
    if case == "T":
        svc.mark_help(c.teacher, uid(), Help(task_id=task, condition="helped", note="提示完整组",
                                             before=Answer(item_id=short["item_id"], text="分不清")))
    text = "" if case == "M" else CASES[case + "_probe_input"]["items"][0]["answer"]
    svc.submit(c.student, uid(), dict(task_id=task, answers=[dict(item_id=short["item_id"], text=text)]))
    assert svc.receive(c.guide, ref)["status"] == "review"
    draft = svc.diagnose(c.teacher, task)
    with pytest.raises(Rejected):
        accept(c, draft, score=0)
    change = accept(c, draft)
    receipt = svc.receive(c.guide, change["ref"])
    assert receipt["status"] == "applied"
    resumed = svc.guide(c.guide)
    assert resumed["snapshot"] == start["snapshot"]
    assert resumed["message"]["next"] == route
    assert svc.student(c.student)["view"] == EX[case + "_student_view"]
    assert len(bodies(c, "first_score")) == 1 and svc.teacher_record(c.teacher)["state"]["score"] == 80
    assert svc.my_answers(c.student, c.task) == original
    assert len(c.calls) == (1 if case == "M" else 2)
    if case != "M":
        system, packet = c.calls[1]
        assert "本次只判读" in system
        assert packet == CASES[case + "_probe_input"]
        assert "草稿" not in str(packet) and "score" not in str(packet)
    if case == "T":
        assert bodies(c, "before_help")[0]["text"] == "分不清"
        assert bodies(c, "evidence")[-1]["help_ref"]
    if case in ("R",):
        with pytest.raises(Rejected):
            svc.request_probe(c.guide, uid(), {**probe(c), "issue_id": uid()})


def test_parallel_submissions_receipts_and_conflicts(testdb):
    c = setup_run(testdb)
    svc = c.service
    payload = paper(c)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(x["submitted"] for x in pool.map(
            lambda _: svc.submit(c.student, "send", payload), range(2)))
    other = payload.model_copy(deep=True)
    other.answers[0] = Answer(item_id="1a", text="改写")
    with pytest.raises(Rejected):
        svc.submit(c.student, "send", other)
    with pytest.raises(Rejected):
        svc.submit(c.student, "fresh", other)
    draft = svc.diagnose(c.teacher, c.task)
    decision = dict(source_ref=draft["source_ref"], action="accept", basis="核实", score=80)
    ref = svc.review(c.teacher, "score", decision)["ref"]
    assert svc.review(c.teacher, "score", decision)["ref"] == ref
    with pytest.raises(Rejected):
        svc.review(c.teacher, "score2", decision)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(x["status"] == "applied" for x in pool.map(
            lambda _: svc.receive(c.guide, ref), range(2)))
    assert [len(bodies(c, k)) for k in ("submission", "application", "first_score")] == [1, 1, 1]
    assert len(bodies(c, "evidence")) == 8


def test_access_checked_before_replay_and_revocation(testdb):
    c, other = setup_run(testdb), setup_run(testdb)
    svc = c.service
    ref = begin_guide(c)["ref"]
    with pytest.raises(Rejected):
        svc.open(c.scope.model_copy(update={"scope_id": uid()}), c.plan, **c.options)
    for wrong in (other.guide, c.student, c.teacher, c.guide.model_copy(update={"actor": "x"}),
                  c.guide.model_copy(update={"scope": c.scope.model_copy(update={"form_revision": "other"})})):
        with pytest.raises(Rejected):
            svc.receive(wrong, ref)
    with pytest.raises(Rejected):
        svc.my_answers(other.student, c.task)
    with pytest.raises(Rejected):
        svc.teacher_record(c.student)
    with pytest.raises(Rejected):
        svc.teacher_record(c.guide)
    with pytest.raises(Rejected):
        svc.submit(c.student.model_copy(update={"actor": "x"}), "send", paper(c))
    with pytest.raises(ValidationError):
        svc.receive(c.guide, {**ref, "score": 100})
    svc.control(c.teacher, uid(), "pause", "核对范围")
    with pytest.raises(Rejected):
        svc.receive(c.guide, ref)
    svc.control(c.teacher, uid(), "resume", "范围核实")
    assert svc.receive(c.guide, ref)["status"] == "applied"
    svc.control(c.teacher, uid(), "revoke", "撤回资料")
    for operation in (lambda: svc.receive(c.guide, ref), lambda: svc.student(c.student),
                      lambda: svc.teacher_record(c.teacher),
                      lambda: svc.submit(c.student, "send", paper(c))):
        with pytest.raises(Rejected):
            operation()


def test_revisions_and_clarification_do_not_rewrite_answer(testdb):
    c = setup_run(testdb)
    svc = c.service
    draft = submit_formal(c)
    first = accept(c, draft, score=80)
    review = dict(source_ref=draft["source_ref"], prior_review_id=first["review_id"],
                  basis="教师私有理由", action="clarify")
    second = svc.review(c.teacher, uid(), review)
    assert svc.receive(c.guide, first["ref"])["status"] == "closed"
    assert svc.student(c.student)["view"]["text"] == c.plan.activities["clarify"].text
    assert "教师私有理由" not in str(svc.student(c.student))
    svc.explain(c.student, uid(), c.task, "我想再说明。")
    with pytest.raises(Rejected):
        svc.review(c.teacher, uid(), review)
    updated = {**review, "prior_review_id": second["review_id"], "action": "correct",
               "revision_note": "保留部分正确，先追问依据。",
               "changes": {"2": dict(conclusion="partial", reason="partial", issues=["gap"],
                                     basis="需补充对名单范围的说明。")}}
    with pytest.raises(Rejected):
        svc.review(c.teacher, uid(), {**updated, "score": 99})
    final = svc.review(c.teacher, uid(), updated)
    svc.receive(c.guide, final["ref"])
    assert svc.guide(c.guide)["message"]["activity_id"] == "explain"
    assert len(bodies(c, "decision")) == 3 and len(bodies(c, "supplement")) == 1
    assert len(bodies(c, "first_score")) == 1
    assert bodies(c, "submission")[0]["entries"]["2"]["text"] == paper(c).answers[2].text
    svc.review(c.teacher, uid(), {**review, "action": "hold", "prior_review_id": final["review_id"]})
    assert svc.student(c.student)["view"] is None
    assert svc.receive(c.guide, final["ref"])["status"] == "closed"


def test_stale_probe_and_skip(testdb):
    c = setup_run(testdb)
    svc = c.service
    with pytest.raises(Rejected):
        svc.control(c.student, uid(), "skip", "跳过")
    begin_guide(c)
    start = probe(c)
    for edit in (dict(prior_revision=5), dict(pool="other"), dict(handoff_id="other")):
        with pytest.raises(Rejected):
            svc.request_probe(c.guide, uid(), {**start, **edit})
    saved = svc.request_probe(c.guide, uid(), start)
    svc.control(c.teacher, uid(), "return", "等待超时，继续原题")
    assert svc.guide(c.guide)["snapshot"] == start["snapshot"]
    assert svc.receive(c.guide, saved)["status"] == "closed"
    with pytest.raises(Rejected):
        svc.request_probe(c.guide, uid(), start)
    ref = svc.request_probe(c.guide, uid(), {**probe(c), "observation": "我还是把相邻整数都看成倍数。"})
    with pytest.raises(Rejected):
        svc.control(c.teacher, uid(), "skip", "跳过")
    assert svc.control(c.student, uid(), "skip", "我主动跳过证明导学")["stage"] == "posttest"
    assert bodies(c, "first_score")[0]["score"] == 80
    assert len(svc.my_answers(c.student, c.task)) == 8
    with pytest.raises(Rejected):
        svc.receive(c.guide, ref)


def test_late_model_answer_is_discarded_and_never_retried(testdb):
    c = setup_run(testdb)
    svc = c.service
    original_model = svc.model
    svc.submit(c.student, "send", paper(c))

    def late(system, packet):
        assert svc.diagnose(c.teacher, c.task)["status"] == "waiting"
        svc.control(c.teacher, uid(), "pause", "课堂暂停")
        svc.control(c.teacher, uid(), "resume", "改由人工处理")
        return original_model(system, packet)

    svc.model = late
    with pytest.raises(Rejected):
        svc.diagnose(c.teacher, c.task)
    assert svc.diagnose(c.teacher, c.task)["status"] == "interrupted"
    assert len(c.calls) == 1 and len(bodies(c, "diagnosis")) == 1


def small_plan():
    p = chapter_one()
    return p.model_copy(update={"questions": [p.questions[5]], "full_coverage": False})


def correction(c, report):
    return c.service.review(c.teacher, uid(), dict(
        source_ref=report["source_ref"], action="correct", basis="教师核对原件",
        revision_note="未采用模型答复", changes={"4": dict(
            conclusion="correct", reason="missing", issues=["missing"], basis="未说明理由。")}))


@pytest.mark.parametrize("mode", ["disabled", "unavailable", "invalid"])
def test_manual_recovery(testdb, mode):
    c = setup_run(testdb, "G", small_plan())
    svc = c.service

    def failing(*_):
        c.calls.append(1)
        if mode == "unavailable":
            raise TimeoutError("不保存底层错误")
        return '{"v":"pretest-draft/1","score":100}'

    svc.model = None if mode == "disabled" else failing
    svc.submit(c.student, uid(), dict(task_id=c.task, answers=[dict(item_id="4", text="一定。")]))
    report = svc.diagnose(c.teacher, c.task)
    assert report["status"] == mode and svc.diagnose(c.teacher, c.task) == report
    assert len(c.calls) == (0 if mode == "disabled" else 1)
    assert "不保存底层错误" not in str(svc.teacher_record(c.teacher))
    with pytest.raises(Rejected):
        accept(c, report)
    svc.receive(c.guide, correction(c, report)["ref"])
    assert svc.guide(c.guide)["message"]["activity_id"] == "explain"


def test_originals_drawing_empty_and_omissions(testdb):
    c = setup_run(testdb, "G", small_plan())
    svc = c.service
    for bad in ([dict(item_id="4", text="  ")], [dict(item_id="not-mine", text="答")],
                [dict(item_id="4", text="答")] * 2):
        with pytest.raises(Rejected):
            svc.submit(c.student, uid(), dict(task_id=c.task, answers=bad))
    with pytest.raises(ValidationError):
        svc.submit(c.student, uid(), dict(task_id=c.task, answers=[
            dict(item_id="4", text="孤立断言", assistance="independent")]))
    payload = dict(task_id=c.task, answers=[dict(item_id="4", drawing="我的图形")])
    svc.submit(c.student, uid(), payload)
    assert svc.diagnose(c.teacher, c.task)["status"] == "manual"
    ev = bodies(c, "evidence")[0]
    assert ev["excerpt"] == "" and ev["anchor_ref"] and ev["assistance"] == "independent"
    assert not c.calls and svc.my_answers(c.student, c.task)[0]["drawing"] == "我的图形"


def test_lost_original_stops_processing(testdb):
    c = setup_run(testdb)
    svc = c.service
    svc.submit(c.student, uid(), paper(c))
    # Simulate an unavailable original only inside this throwaway cluster.
    with testdb() as db:
        db.execute("UPDATE pretest_sim.records SET category='offline' "
                   "WHERE scope_id=%s AND category='evidence'", (c.scope.scope_id,))
    with pytest.raises(Rejected):
        svc.diagnose(c.teacher, c.task)
    assert not c.calls and not bodies(c, "diagnosis")


def test_generated_packets_follow_wire_schemas(testdb):
    import subprocess

    c = setup_run(testdb)
    svc = c.service
    items = [c.scope.model_dump(), begin_guide(c)["ref"], svc.student(c.student)["view"]]
    items.append(svc.request_probe(c.guide, uid(), probe(c)))
    short = svc.student(c.student)
    items.append(short["view"])
    c.case = "R"
    svc.submit(c.student, uid(), dict(task_id=short["task_id"], answers=[
        dict(item_id=short["item_id"], text=CASES["R_probe_input"]["items"][0]["answer"])]))
    change = accept(c, svc.diagnose(c.teacher, short["task_id"]))
    items.extend([change["ref"], svc.receive(c.guide, change["ref"]), svc.student(c.student)["view"]])
    for record in svc.teacher_record(c.teacher)["records"]:
        body = record["body"]
        if isinstance(body, dict) and body.get("v") == "pretest/1":
            items.append(body)
        if record["category"] == "diagnosis":
            items.extend([body["packet"], body["draft"]])
    assert {p["kind"] for p in items} == {
        "ref", "receipt", "scope", "evidence", "checkpoint", "review", "handoff",
        "probe_request", "probe_result", "student_view", "formal_input", "formal_draft",
        "probe_input", "probe_draft",
    }
    # Validate actual backend output against the frozen schemas, with no additional packages.
    script = """
    $ErrorActionPreference = 'Stop'
    $packets = [Console]::In.ReadToEnd() | ConvertFrom-Json -AsHashtable -DateKind String
    foreach ($packet in $packets) {
        $schema = if ($packet.v -eq 'pretest/1') {'handoff.schema.json'} else {'draft.schema.json'}
        $text = ConvertTo-Json -InputObject $packet -Depth 32 -Compress
        if (-not (Test-Json -Json $text -SchemaFile $schema)) { throw $packet.kind }
    }
    """
    subprocess.run(["pwsh", "-NonInteractive", "-NoProfile", "-Command", script],
                   cwd=DOCS, check=True, input=json.dumps(items).encode("ascii"),
                   timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def test_partial_manual_action_with_private_unresolved_entries(testdb):
    c = setup_run(testdb)
    svc = c.service
    svc.model = None
    draft = submit_formal(c)
    decision = dict(source_ref=draft["source_ref"], action="correct", focus_item="2",
                    basis="先核对可确认的范围", revision_note="独立复核名单判断",
                    changes={"2": dict(conclusion="partial", reason="invalid", issues=["concept"],
                                        basis="只列部分名单，不能保证出现。")})
    with pytest.raises(Rejected):
        svc.review(c.teacher, uid(), {**decision, "score": 90})
    change = svc.review(c.teacher, uid(), decision)
    svc.receive(c.guide, change["ref"])
    assert [i["item_id"] for i in svc.guide(c.guide)["message"]["findings"]] == ["2"]
    assert svc.student(c.student)["view"] == EX["H_student_view"]
    assert not bodies(c, "first_score")


def test_expiration_blocks_replay_and_new_calls(testdb):
    c = setup_run(testdb)
    svc = c.service
    ref = begin_guide(c)["ref"]
    with testdb() as db:
        db.execute("UPDATE pretest_sim.runs SET expires_at=clock_timestamp() "
                   "WHERE scope_id=%s", (c.scope.scope_id,))
    with pytest.raises(Rejected):
        svc.receive(c.guide, ref)
    with pytest.raises(Rejected):
        svc.teacher_record(c.teacher)
    with pytest.raises(Rejected):
        svc.diagnose(c.teacher, c.task)
    assert len(c.calls) == 1


def test_probe_pending_result_invalidated_atomically(testdb):
    c = setup_run(testdb)
    svc = c.service
    begin_guide(c)
    start = probe(c)
    svc.request_probe(c.guide, uid(), start)
    short = svc.student(c.student)
    svc.submit(c.student, uid(), dict(task_id=short["task_id"], answers=[dict(item_id=short["item_id"])]))
    change = accept(c, svc.diagnose(c.teacher, short["task_id"]))
    svc.control(c.teacher, uid(), "return", "先沿用原题")
    assert svc.receive(c.guide, change["ref"])["status"] == "closed"
    assert svc.guide(c.guide)["snapshot"] == start["snapshot"]
    assert len(bodies(c, "application")) == 1
