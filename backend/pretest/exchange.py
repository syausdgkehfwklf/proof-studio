"""Resolve references privately. Never accept a caller's copy of a diagnosis, question or scene."""
from .contracts import require
from .records import active_probe, evidence, originals
from .repository import fingerprint, new_task, uid, wire


def activity_for(run, message):
    activities = list(run.plan.activities.values())
    for p in run.plan.probes:
        activities.extend((p.resume, p.support, p.uncertain))
    for activity in activities:
        if (activity.question_ref, activity.activity_id) == (
                message["question_ref"], message["activity_id"]):
            return activity
    require(False, "活动或已审问题已失效")


def request_probe(run, start):
    s = run.state
    snap = start.snapshot
    require(s["stage"] == "guide" and start.handoff_id == s["handoff"]
            and start.prior_revision == s["revision"], "导学任务或进度已变化")
    active = current_message(run)
    require(snap.activity_id == active["activity_id"], "活动不符")
    probe = next((p for p in run.plan.probes if (p.pool, p.node_id) == (start.pool, snap.node_id)), None)
    require(probe and probe.resume.activity_id == snap.activity_id, "没有合适的已审短题")
    observed = " ".join(start.observation.split())
    clarified = " ".join(start.clarification.split())
    require(observed != clarified, "须先就地澄清")
    key = fingerprint([snap.node_id, observed])
    require(key not in s["used"], "同一证据不能反复出题")
    s["used"].append(key)
    refs = []
    for origin, text in (("guide", start.observation), ("clarification", start.clarification)):
        source = run.append("turn", dict(guide_task_id=s["guide_task"], text=text, origin=origin))
        refs.append(evidence(run, origin, source, snap.node_id, text,
                             help_record={"condition": "unknown"})["evidence_id"])
    prior = run.append("before_probe", {k: s[k] for k in ("task", "current", "request", "checkpoint")})
    s["revision"] += 1
    cp = run.packet("checkpoint", checkpoint_id=uid(), checkpoint_revision=s["revision"],
                    guide_task_id=s["guide_task"], stage="guide", node_id=snap.node_id,
                    activity_id=snap.activity_id, scene_ref=run.append("scene", snap.scene),
                    draft_ref=run.append("scratch", snap.draft), hints_ref=run.append("hints", snap.hints),
                    pending=snap.pending)
    s["checkpoint"] = run.append("checkpoint", cp, cp["checkpoint_id"])
    require(restore(run) == snap.model_dump(), "断点不可恢复")
    task = new_task("probe")
    request = run.packet("probe_request", message_id=uid(), task_id=task["task_id"], stage="guide",
                         handoff_id=s["handoff"], guide_task_id=s["guide_task"],
                         checkpoint_id=s["checkpoint"], checkpoint_revision=s["revision"],
                         issue_id=start.issue_id, skill=probe.item.skill, new_evidence_id=refs[0],
                         clarification_id=refs[1], question_scope_ref=probe.pool, question=probe.question,
                         branches=[dict(activity_id=probe.resume.activity_id, interpretation=probe.resume_if),
                                   dict(activity_id=probe.support.activity_id, interpretation=probe.support_if)])
    ref = run.append("probe_request", request, request["message_id"])
    s.update(task=task, stage="probe", request=ref, before_probe=prior, returned_checkpoint=None)
    return wire("ref", message_id=ref)


def restore(run, checkpoint=None):
    cp = run.get("checkpoint", checkpoint or run.state["checkpoint"])
    require(cp["guide_task_id"] == run.state["guide_task"], "断点不属于当前任务")
    return dict(node_id=cp["node_id"], activity_id=cp["activity_id"], pending=cp["pending"],
                scene=run.get("scene", cp["scene_ref"]), draft=run.get("scratch", cp["draft_ref"]),
                hints=run.get("hints", cp["hints_ref"]))


def current_message(run):
    state = run.state
    require(state["stage"] == "guide" and state["current"] in state["applied"]
            and state["current"] not in state["closed"], "尚无有效导学交接")
    kind = "handoff" if state["current"] == state["handoff"] else "probe_result"
    return run.get(kind, state["current"])


def receive(run, ref):
    s, task = run.state, run.task
    mid = ref.message_id

    def receipt(status):
        return wire("receipt", message_id=mid, status=status)

    if mid in s["closed"]:
        return receipt("closed")
    if mid in s["applied"]:
        return receipt("applied")
    if mid == s["request"]:
        if s["stage"] == "guide":
            return receipt("closed")
        return receipt("review" if task["submission"] else "waiting")
    require(mid == task["pending"] and s["stage"] == task["mode"], "当前任务没有该交接")
    probe = task["mode"] == "probe"
    msg = run.get("probe_result" if probe else "handoff", mid)
    decision = run.get("decision", task["review"])
    require(decision["action"] in ("accept", "correct") and decision["source_ref"] == task["source"]
            and msg["review_id"] == task["review"] and msg["scope_id"] == run.scope_id
            and msg["message_id"] == mid, "教师决定或任务范围失效")
    entries = originals(run)
    restored = None
    if probe:
        active_probe(run)
        request = run.get("probe_request", s["request"])
        require(msg["request_id"] == s["request"] and msg["checkpoint_id"] == s["checkpoint"]
                and msg["checkpoint_revision"] == s["revision"] and msg["issue_id"] == request["issue_id"]
                and msg["probe_submission_ref"] == task["submission"], "原请求、疑点或断点不符")
        for field in ("new_evidence_id", "clarification_id"):
            ev = run.get("evidence", request[field])
            run.get("turn", ev["origin_ref"])
        restored = restore(run)
        items = [msg["finding"]]
    else:
        require(msg["submission_ref"] == task["submission"] and msg["task_id"] == task["task_id"],
                "正式前测与提交不符")
        items = msg["findings"]
        s["handoff"] = mid
    for f in items:
        require(f["evidence_id"] == entries.get(f["item_id"], {}).get("evidence_id"), "交接证据错配")
    activity = activity_for(run, msg)
    run.append("application", dict(message_id=mid, from_stage=s["stage"], to_stage="guide",
                                   previous=s["current"], activity_id=activity.activity_id,
                                   revision=s["revision"], review_id=task["review"],
                                   checkpoint_id=s["checkpoint"] if restored else None))
    s["applied"].append(mid)
    s.update(stage="guide", current=mid)
    task["pending"] = None
    return receipt("applied")


def student_view(run):
    state = run.state
    if run.task.get("clarification"):
        display, text = "follow_up", run.plan.activities["clarify"].text
    elif state["stage"] == "guide":
        message = current_message(run)
        display = "first_question" if message["kind"] == "handoff" else "follow_up"
        text = activity_for(run, message).text
    elif state["stage"] == "probe" and not run.task["submission"]:
        display, text = "probe", active_probe(run).item.question
    else:
        return None
    return wire("student_view", stage="guide", display=display, text=text)


def guide_view(run):
    current = current_message(run)
    cp = run.state.get("returned_checkpoint") or run.state["checkpoint"]
    return dict(handoff_id=run.state["handoff"], revision=run.state["revision"], message=current,
                snapshot=restore(run, cp) if cp else None)
