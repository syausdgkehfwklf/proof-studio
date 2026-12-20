"""2.2.10 acceptance. Public service methods, independent labels, isolated storage."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import pytest

from backend.pretest import PretestService, chapter_one
from backend.pretest.contracts import Access, Rejected, Scope
from backend.pretest.repository import initialize
from evaluation.pretest_2210.replay import ANSWERS, LocalDraft, ROOT, paper
from pretest_database import private_pg as private_pg


EXPECTED = json.loads((ROOT / "expected.json").read_text("utf8"))
SNAPSHOT = dict(node_id="p015-4-product", activity_id="condition-cards",
                scene="已连 q 到 N，待说明 q 到 P", draft="保留虚线，不替我补齐。",
                hints=["先区分两条关系。"], pending="下一条线根据哪一项？")


def token():
    return uuid4().hex


@pytest.fixture(scope="module")
def db(private_pg):
    initialize(private_pg)
    return private_pg


class Trial:
    def __init__(self, db, formal, short=None):
        self.script = LocalDraft(formal, short)
        self.svc = PretestService(db, self.script)
        scope = Scope(scope_id=token(), mode="simulation", learner_ref=token(), course_id="math",
                      lesson_id="lesson", topic_id="primes", objective_id="identify-conditions",
                      course_revision="v2", form_revision="v1", rubric_revision="v1", attempt_id="one")
        self.student = Access(role="student", actor=scope.learner_ref, scope=scope)
        self.teacher = Access(role="teacher", actor="instructor", scope=scope)
        self.guide = Access(role="guide", actor="coach", scope=scope)
        plan = chapter_one()
        config = ANSWERS["conditions"].get(formal, {})
        for i, q in enumerate(plan.questions):
            if q.item_id in (config.get("omit"), config.get("optional")):
                plan.questions[i] = q.model_copy(update={"selected": q.item_id != config.get("omit"),
                                                         "required": False})
        self.formal = self.svc.open(scope, plan, teacher_id="instructor", guide_id="coach",
                                    expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
        for condition in ("helped", "unknown"):
            if condition in config:
                self.mark(self.formal, config[condition], condition)
        self.entries = paper(formal)
        self.submit(self.formal, self.entries)

    def mark(self, task, key, condition):
        self.svc.mark_help(self.teacher, token(), dict(
            task_id=task, before=dict(item_id=key, text="这是提示前的独立记录。"),
            condition=condition, note="教师专用的作答条件说明"))

    def submit(self, task, entries):
        self.svc.submit(self.student, token(), dict(task_id=task,
                        answers=[dict(item_id=k, text=v) for k, v in entries.items()]))
        self.report = self.svc.diagnose(self.teacher, task)
        assert self.svc.student(self.student)["view"] is None
        self.audit = self.journal("diagnosis")[-1]

    def journal(self, category):
        return [r["body"] for r in self.svc.teacher_record(self.teacher)["records"]
                if r["category"] == category]

    def decide(self, action="accept", **extra):
        return self.svc.review(self.teacher, token(), dict(
            source_ref=self.report["source_ref"], action=action, basis="教师内部核对说明", **extra))

    def apply(self, decision):
        ref = decision["ref"]
        assert self.svc.receive(self.guide, ref)["status"] == "applied"
        return self.svc.guide(self.guide)

    def ask(self):
        handoff = self.apply(self.decide(score=76))
        self.request = dict(
            handoff_id=handoff["handoff_id"], prior_revision=handoff["revision"],
            pool="pool-grouping", issue_id=token(), observation="除得尽后面那个数就能除尽前一个。",
            clarification="前面只少一枚，为什么不能仍按原数分组？", snapshot=SNAPSHOT)
        self.svc.request_probe(self.guide, token(), self.request)
        question = self.svc.student(self.student)
        assert question["stage"] == "guide" and question["view"]["display"] == "probe"
        return question

    def short(self):
        question = self.ask()
        short = self.script.probe
        if short in ANSWERS["probeConditions"]:
            self.mark(question["task_id"], question["item_id"], ANSWERS["probeConditions"][short])
        self.submit(question["task_id"], {question["item_id"]: ANSWERS["probe"][short]})
        assert len(self.script.calls) == (1 if short == "P05" else 2)
        if short != "P05":
            _, packet = self.script.calls[-1]
            assert packet["kind"] == "probe_input" and len(packet["items"]) == 1
            assert packet["items"][0]["answer"] == ANSWERS["probe"][short]
            assert all(s not in str(packet) for s in ("score", "q 到 P", "校报", "提示前", "教师专用"))

    def check_neutral(self):
        with pytest.raises(Rejected):
            self.decide()
        self.decide("clarify")
        view = self.svc.student(self.student)["view"]
        assert view["text"] == chapter_one().activities["clarify"].text
        with pytest.raises(Rejected):
            self.svc.guide(self.guide)

    def student_question(self, label):
        view = self.svc.student(self.student)["view"]
        assert set(view) == {"v", "kind", "stage", "display", "text"}
        assert view["stage"] == "guide" and "教师内部" not in view["text"]
        assert view["text"].strip() and "标准答案" not in view["text"]
        assert self.svc.guide(self.guide)["message"]["question_ref"] == label["question"]
        plan = chapter_one()
        bank = list(plan.activities.values())
        for p in plan.probes:
            bank.extend([p.resume, p.support, p.uncertain])
        assert [a.text for a in bank if a.question_ref == label["question"]] == [view["text"]]
        return view["text"]


@pytest.mark.parametrize("case", EXPECTED["formal"])
def test_teaching_routes(db, case):
    t = Trial(db, case)
    label = EXPECTED["formal"][case]
    packet = t.script.calls[0][1]
    assert [x["answer"] for x in packet["items"]] == [s for s in t.entries.values() if s.strip()]
    assert packet["coverage"] == ("part" if case in ("A16", "A17") else "full")
    if label["judgment"] == "hold":
        assert label["item"] in t.audit["blocked"]
        t.check_neutral()
        return
    if case == "A17":
        # Partial coverage with all visible text correct must wait for a teacher.
        assert t.report["status"] == "review"
        with pytest.raises(Rejected):
            t.decide()
        decision = t.decide("correct", focus_item="4", revision_note="只问未答项，不推断概念问题。", score=76)
    else:
        assert t.report["status"] == "ready", t.audit["blocked"]
        decision = t.decide(score=76)
    msg = t.apply(decision)["message"]
    assert msg["activity_id"] == label["activity"]
    t.student_question(label)
    found = msg["findings"]
    if label["item"] == "all":
        assert len(found) == 8 and all(x["judgment"] == "independent" for x in found)
    else:
        assert (found[0]["item_id"], found[0]["judgment"]) == (label["item"], label["judgment"])
    if case == "A07":
        assert set(t.audit["verdicts"]["5"]["issues"]) == {"calculation", "example"}
    if case == "A15":
        assert [x["item_id"] for x in found] == ["2", "5"]
        assert all(x["judgment"] == "difficulty" for x in found)
    if case == "A16":
        assert found[1]["judgment"] == "unassessed" and found[1]["evidence_id"] is None
    if case == "A17":
        assert found[0]["evidence_id"] and found[0]["assistance"] == "none"
    assert [r["score"] for r in t.journal("first_score")] == [76]


@pytest.mark.parametrize("case", EXPECTED["probe"])
def test_short_return(db, case):
    t = Trial(db, "A02", case)
    t.short()
    label = EXPECTED["probe"][case]
    if label["judgment"] == "hold":
        t.check_neutral()
        return
    resumed = t.apply(t.decide())
    assert resumed["snapshot"] == SNAPSHOT
    msg = resumed["message"]
    assert (msg["finding"]["judgment"], msg["next"]) == (label["judgment"], label["next"])
    text = t.student_question(label)
    if case in ("P04", "P06"):
        assert "提示" not in text
    assert [x["score"] for x in t.journal("first_score")] == [76]
    assert {a["item_id"]: a["text"] for a in t.svc.my_answers(t.student, t.formal)} == t.entries


@pytest.mark.parametrize("case", EXPECTED["must_hold"])
def test_bad_draft_stays_private(db, case):
    probe = case in ANSWERS["probe"]
    t = Trial(db, "A02" if probe else case, case if probe else None)
    if probe:
        t.short()
    item, why = EXPECTED["must_hold"][case]
    assert t.report["status"] in ("invalid", "review"), why
    if case == "B11":
        assert t.report["status"] == "invalid"
    else:
        assert item in t.audit["blocked"] or (case == "B12" and t.audit.get("focus_warning")), why
    with pytest.raises(Rejected):
        t.decide()
    assert t.svc.student(t.student)["view"] is None
    assert len(t.journal("application")) == int(probe)
    assert len(t.journal("first_score")) == int(probe)


def test_teacher_corrects_single_item_and_keeps_original_math(db):
    t = Trial(db, "B07")
    assert "4" in t.audit["blocked"]
    decision = t.decide("correct", revision_note="更正减法，保留正确的最终猜想和单例问题。",
                        changes={"4": dict(conclusion="correct", reason="invalid",
                                           issues=["calculation", "example"],
                                           basis="减法算错且只尝试了一例。")}, score=76)
    msg = t.apply(decision)["message"]
    assert msg["question_ref"] == "first-calc"
    assert msg["findings"][0]["judgment"] == "clarify"
    assert t.journal("diagnosis")[0]["draft"]["items"][5]["issues"] == ["example"]
    assert set(t.journal("confirmed")[0]["changes"]["4"]["issues"]) == {"calculation", "example"}
    original = t.svc.my_answers(t.student, t.formal)
    assert next(a for a in original if a["item_id"] == "4")["text"] == t.entries["4"]


def test_correction_retires_pending_short_result(db):
    t = Trial(db, "A02", "P01")
    t.short()
    initial = t.decide("correct", revision_note="模拟教师误把解释看作缺失。",
                       changes={"short-Q26": dict(conclusion="correct", reason="missing",
                                                    issues=["missing"], basis="暂缺依据。")})
    fixed = t.decide("correct", prior_review_id=initial["review_id"], revision_note="核对原式，余量已写出。",
                     changes={"short-Q26": dict(conclusion="correct", reason="sufficient",
                                                 issues=[], basis="说明完整分组后多两枚。")})
    assert t.svc.receive(t.guide, initial["ref"])["status"] == "closed"
    with pytest.raises(Rejected):
        t.decide("hold", prior_review_id=initial["review_id"])
    resumed = t.apply(fixed)
    assert resumed["snapshot"] == SNAPSHOT
    assert resumed["message"]["next"] == "resume"
    assert len(t.journal("first_score")) == 1 and len(t.journal("application")) == 2


def test_cancellation_during_callback_keeps_the_previous_scene(db):
    t = Trial(db, "A02", "P01")
    q = t.ask()
    task = q["task_id"]
    t.svc.submit(t.student, token(), dict(task_id=task, answers=[
        dict(item_id=q["item_id"], text=ANSWERS["probe"]["P01"])]))

    def delayed(system, raw):
        t.svc.control(t.teacher, token(), "return", "课堂转回刚才的图")
        return t.script(system, raw)

    t.svc.model = delayed
    with pytest.raises(Rejected):
        t.svc.diagnose(t.teacher, task)
    with pytest.raises(Rejected):
        t.svc.diagnose(t.teacher, task)
    assert len(t.script.calls) == 2 and len(t.journal("diagnosis")) == 1
    assert t.svc.guide(t.guide)["snapshot"] == SNAPSHOT
    assert not t.journal("probe_result") and len(t.journal("submission")) == 2


def test_interrupted_commit_and_fresh_process_retry(db):
    from contextlib import contextmanager

    t = Trial(db, "A02", "P01")
    t.short()
    decision = t.decide()
    ref = decision["ref"]

    @contextmanager
    def interrupted():
        with db() as connection:
            yield connection
            raise RuntimeError("模拟提交前中断")

    with pytest.raises(RuntimeError, match="模拟提交前中断"):
        PretestService(interrupted).receive(t.guide, ref)
    assert len(t.journal("application")) == 1
    assert t.svc.student(t.student)["view"] is None
    t.svc = PretestService(db)
    assert t.apply(decision)["snapshot"] == SNAPSHOT
    assert t.svc.receive(t.guide, ref)["status"] == "applied"
    assert len(t.journal("application")) == 2


def test_second_probe_cannot_be_overwritten_by_previous_delivery(db):
    t = Trial(db, "A02", "P01")
    t.short()
    decision = t.decide()
    active = t.apply(decision)
    updated = {**SNAPSHOT, "draft": "第二次画图已多连了一条线。"}
    new = {**t.request, "snapshot": updated, "prior_revision": active["revision"],
           "observation": "组数不是整数时也该能分完。", "clarification": "还没分清满袋和有剩余。"}
    t.svc.request_probe(t.guide, token(), new)
    before = t.svc.student(t.student)
    t.svc.receive(t.guide, decision["ref"])
    assert t.svc.student(t.student) == before
    t.svc.control(t.teacher, token(), "return", "教师恢复第二次图形")
    assert t.svc.guide(t.guide)["snapshot"] == updated
    assert len(t.journal("first_score")) == 1 and len(t.journal("application")) == 2


def test_waiting_withdrawal_forbids_cached_decision_and_replay(db):
    t = Trial(db, "A02", "P03")
    t.short()
    ref = t.decide()["ref"]
    t.svc.control(t.teacher, token(), "pause", "暂停等待复核")
    with pytest.raises(Rejected):
        t.svc.receive(t.guide, ref)
    t.svc.control(t.teacher, token(), "revoke", "课程撤回本次授权")
    for operation in (lambda: t.svc.receive(t.guide, ref), lambda: t.svc.student(t.student),
                      lambda: t.svc.teacher_record(t.teacher), lambda: t.svc.guide(t.guide)):
        with pytest.raises(Rejected):
            operation()
