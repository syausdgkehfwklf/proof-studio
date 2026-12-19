"""In-process backend for pretest/1. No platform registration or implicit network access."""
from pathlib import Path

from . import diagnosis, exchange, records, reviews
from .contracts import Help, Plan, ProbeStart, Reference, Review, Submission, require
from .repository import Repository, identifier, uid


def chapter_one():
    return Plan.model_validate_json(Path(__file__).with_name("chapter_one.json").read_bytes())


def _finish(run, report):
    report.update(submission_ref=run.task["submission"], task_id=run.task["task_id"])
    source = run.append("diagnosis", report)
    run.task.update(source=source, claim=None)
    return dict(source_ref=source, status=report["status"])


def _control(run, action, note):
    s, task = run.state, run.task
    require(isinstance(note, str) and note.strip() and len(note) <= 240, "请注明处理原因")
    require(s["status"] == "active" or action in ("resume", "revoke"), "请先恢复当前任务")
    if task["claim"] and action in ("pause", "interrupt"):
        # Any later worker loses its claim. Keep a teacher-only manual recovery path.
        _finish(run, dict(status="interrupted", verdicts={}, blocked={}, focus="hold"))
    elif action == "interrupt":
        require(False, "没有正在判读的任务")
    if action == "pause":
        s["status"] = "paused"
    elif action == "resume":
        require(s["status"] == "paused", "任务未暂停")
        s["status"] = "active"
    elif action in ("skip", "revoke"):
        if action == "skip":
            require(s["stage"] in ("guide", "probe") and s["handoff"], "只能跳过证明导学")
            s["stage"] = "posttest"
        s["status"] = "skipped" if action == "skip" else "revoked"
        s.update(current=None, request=None, checkpoint=None)
        task.update(claim=None, pending=None)
    elif action == "return":
        require(s["stage"] == "probe", "没有进行中的短诊断")
        # Restore only the previously authorized activity. Never infer an answer or a grade.
        prior = run.get("before_probe", s["before_probe"])
        for mid in (s["request"], task["pending"]):
            if mid:
                s["closed"].append(mid)
        restore_ref = s["checkpoint"]
        exchange.restore(run)
        s.update(task=prior["task"], current=prior["current"], stage="guide",
                 request=prior["request"], checkpoint=prior["checkpoint"],
                 returned_checkpoint=restore_ref)
        s["revision"] += 1
    elif action != "interrupt":
        require(False, "未知操作")
    result = dict(stage=s["stage"], status=s["status"])
    run.append("control", dict(action=action, note=note, task_id=task["task_id"], **result))
    return result


class PretestService:
    """Access is supplied by a trusted host. 'model' is an optional synchronous local simulator."""

    def __init__(self, connect, model=None):
        self.store = Repository(connect)
        self.model = model

    def open(self, scope, plan, *, teacher_id, guide_id, expires_at):
        return self.store.open(scope, plan, teacher_id, guide_id, expires_at)

    def teacher_record(self, access):
        with self.store.locked(access, "teacher", paused=True, history=True) as run:
            return dict(scope=access.scope.model_dump(), plan=run.plan.model_dump(),
                        state=run.state, records=run.history())

    def student(self, access):
        with self.store.locked(access, "student") as run:
            stage, task = run.state["stage"], run.task
            result = dict(stage="guide" if stage == "probe" else stage, view=exchange.student_view(run))
            if stage in ("formal", "probe"):
                result.update(task_id=task["task_id"], submitted=bool(task["submission"]))
                if stage == "formal":
                    result["paper"] = [
                        q.model_dump(include={"item_id", "question", "required"})
                        for q in run.plan.questions if q.selected
                    ]
                else:
                    result["item_id"] = records.active_probe(run).item.item_id
            return result

    def my_answers(self, access, task_id):
        identifier.validate_python(task_id)
        with self.store.locked(access, "student", history=True) as run:
            row = run.db.execute(
                "SELECT body FROM pretest_sim.records WHERE scope_id=%s AND category='submission' "
                "AND body->>'task_id'=%s", (run.scope_id, task_id)).fetchone()
            require(row, "尚无本次提交")
            return [{k: v[k] for k in ("item_id", "text", "drawing")}
                    for v in row["body"]["entries"].values()]

    def explain(self, access, op_id, task_id, note):
        # A supplement never replaces the submitted answer or silently changes the verdict.
        with self.store.locked(access, "student") as run:
            def save():
                require(task_id == run.task["task_id"] and run.task["submission"]
                        and isinstance(note, str) and 0 < len(note.strip()) and len(note) <= 2400,
                        "请提供当前提交的补充说明")
                run.append("supplement", dict(submission=run.task["submission"], note=note))
                return {"saved": True}
            return run.operate(op_id, "explain", [task_id, note], save)

    def _command(self, access, role, op_id, payload, function):
        with self.store.locked(access, role) as run:
            return run.operate(op_id, function.__name__, payload.model_dump(),
                               lambda: function(run, payload))

    def mark_help(self, access, op_id, event: Help):
        return self._command(access, "teacher", op_id, Help.model_validate(event), records.mark_help)

    def submit(self, access, op_id, submission: Submission):
        return self._command(access, "student", op_id, Submission.model_validate(submission), records.submit)

    def diagnose(self, access, task_id):
        with self.store.locked(access, "teacher") as run:
            task = run.task
            require(task["task_id"] == task_id and task["submission"], "当前任务尚未确认提交")
            if task["source"]:
                report = run.get("diagnosis", task["source"])
                return dict(source_ref=task["source"], status=report["status"])
            if task["claim"]:
                return dict(source_ref=None, status="waiting")
            entries, questions = records.originals(run), records.questions(run)
            full, probe = run.plan.full_coverage, task["mode"] == "probe"
            claim = uid()
            task["claim"] = claim
            run.append("claim", dict(task_id=task_id, submission=task["submission"]), claim)

        # No transaction or lock held during the single model call.
        report = diagnosis.diagnose(self.model, questions, entries, full=full, probe=probe)
        with self.store.locked(access, "teacher") as run:
            require(run.task["claim"] == claim and run.task["task_id"] == task_id,
                    "任务已变更，迟到的草稿失效")
            return _finish(run, report)

    def review(self, access, op_id, decision: Review):
        return self._command(access, "teacher", op_id, Review.model_validate(decision), reviews.decide)

    def receive(self, access, ref: Reference):
        ref = Reference.model_validate(ref)
        with self.store.locked(access, "guide") as run:
            return exchange.receive(run, ref)

    def guide(self, access):
        with self.store.locked(access, "guide") as run:
            return exchange.guide_view(run)

    def request_probe(self, access, op_id, start: ProbeStart):
        return self._command(access, "guide", op_id, ProbeStart.model_validate(start), exchange.request_probe)

    def control(self, access, op_id, action, note):
        role = "student" if action == "skip" else "teacher"
        with self.store.locked(access, role, paused=role == "teacher") as run:
            return run.operate(op_id, "control", [action, note], lambda: _control(run, action, note))
