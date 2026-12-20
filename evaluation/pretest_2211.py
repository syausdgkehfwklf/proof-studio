"""Reproducible 2.2.11 demonstration. The caller supplies a throwaway database factory."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.collaboration import PretestHub
from backend.pretest import chapter_one, registry
from backend.pretest.contracts import Access, Scope
from backend.pretest.repository import initialize, uid
from evaluation.pretest_2210.replay import ANSWERS, LocalDraft, paper


def provision_lab(connect):
    """Opt-in only. Create the real platform schema in a fresh local test instance."""
    schema = Path(__file__).resolve().parents[1] / "backend/schema.sql"
    with connect() as con:
        # Fail closed before any DDL if a non-fixture connection was supplied by mistake.
        check = con.execute("""SELECT current_user AS actor,
                               to_regnamespace('teaching') IS NULL AS isolated""").fetchone()
        if check["actor"] != "pt_fixture" or not check["isolated"]:
            raise RuntimeError("仅允许使用独立临时测试实例")
        con.execute("CREATE EXTENSION vector WITH SCHEMA public")
        con.execute("CREATE SCHEMA pretest_lab")
        con.execute("SET LOCAL search_path TO pretest_lab, public")
        con.execute(schema.read_text("utf8"))
        installed = registry.register(con)
    initialize(connect)
    return installed


class Simulation:
    """Trusted host with separate teacher, learner and guide identities. Uses no platform DSN."""

    def __init__(self, connect, formal="A02", probe="P01", **options):
        self.script = LocalDraft(formal, probe)
        self.hub = PretestHub(connect, self.script, **options)
        self.service = self.hub.service
        self.scope = scope = Scope(
            mode="simulation", scope_id=uid(), course_id="math", course_revision="v2",
            lesson_id="first", topic_id="primes", objective_id="reasoning", attempt_id="first",
            form_revision="paper-v1", rubric_revision="rubric-v1", learner_ref=uid())
        self.teacher = Access(role="teacher", actor=uid(), scope=scope)
        self.student = Access(role="student", actor=scope.learner_ref, scope=scope)
        self.guide = Access(role="guide", actor=registry.GUIDE, scope=scope)
        self.task = self.service.open(
            scope, chapter_one(), teacher_id=self.teacher.actor, guide_id=registry.GUIDE,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
        self.service.submit(self.student, uid(), dict(task_id=self.task, answers=[
            dict(item_id=key, text=text) for key, text in paper(formal).items()]))

    def approve(self, task_id=None):
        task_id = task_id or self.task
        receipt = self.hub.diagnose(self.teacher, task_id)
        if receipt["status"] != "review":
            raise RuntimeError("未取得待审回执")
        current = self.service.teacher_record(self.teacher)["state"]["task"]
        # Explicit simulated teacher decision. Never submitted to a model or stored in tasks.
        return self.service.review(self.teacher, uid(), dict(
            source_ref=current["source"], action="accept", basis="教师审阅专用，核对完毕。",
            score=76 if task_id == self.task else None))

    def begin(self):
        result = self.approve()
        self.hub.deliver(self.guide, result["ref"])
        return self.hub.guide(self.guide)

    def question(self):
        current = self.hub.guide(self.guide)
        return dict(handoff_id=current["handoff_id"], prior_revision=current["revision"],
                    pool="pool-grouping", issue_id=uid(),
                    observation="前面一个也能分成整组。", clarification="少一颗为什么会有余数？",
                    snapshot=dict(node_id="p015-4-product", activity_id=current["message"]["activity_id"],
                                  scene="已连 q 到 N，待核对 q 到 P", draft="留着这段原始草稿",
                                  hints=["先说明条件"], pending="哪条条件能说明下一步？"))

    def answer_short(self):
        task = self.service.student(self.student)
        self.service.submit(self.student, uid(), dict(task_id=task["task_id"], answers=[
            dict(item_id=task["item_id"], text=ANSWERS["probe"][self.script.probe])]))
        return task["task_id"]
