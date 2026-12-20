"""Teacher decisions, independent of transport and model routing."""
from datetime import datetime, timezone

from .contracts import require
from .diagnosis import findings, focus, select_activity
from .records import active_probe, originals, questions
from .repository import uid, wire


def handoff(run, review_id, findings_by_id, verdicts, target):
    plan, task = run.plan, run.task
    if target == "challenge":
        require(plan.full_coverage and all(f["judgment"] == "independent"
                                          for f in findings_by_id.values()), "挑战需要整卷独立依据")
        included = list(findings_by_id.values())
        skills = list(dict.fromkeys(x["skill"] for x in included))
        activity = plan.activities.get("challenge")
    else:
        q = next((q for q in plan.questions if q.item_id == target and q.selected), None)
        require(q is not None, "请指定已测的优先项")
        included = [findings_by_id[k] for k in [target, *q.related] if k in findings_by_id]
        skills = [q.skill]
        activity = select_activity(plan, q, included[0], verdicts.get(target))
    require(activity, "没有匹配的已审活动")
    return run.packet("handoff", message_id=uid(), task_id=task["task_id"], stage="pretest",
                      submission_ref=task["submission"], review_id=review_id, findings=included,
                      focus=skills, activity_id=activity.activity_id, question_ref=activity.question_ref,
                      rationale=included[0]["basis"] if target != "challenge" else "本轮各项均有独立依据。",
                      recheck=activity.recheck)


def result(run, review_id, finding):
    state = run.state
    probe = active_probe(run)
    origin = run.get("probe_request", state["request"])
    j = finding["judgment"]
    route = {"independent": "resume", "difficulty": "support"}.get(j, "uncertain")
    activity = getattr(probe, route)
    if route == "uncertain":
        key = "probe-blank" if j == "unanswered" else f"probe-{j}"
        activity = run.plan.activities.get(key, activity)
    if route == "resume":
        finding["uncertainty"] = "回原题后仍需独立说明原来的推理。"
    return run.packet("probe_result", message_id=uid(), task_id=uid(), stage="guide",
                      request_id=state["request"], checkpoint_id=state["checkpoint"],
                      checkpoint_revision=state["revision"], issue_id=origin["issue_id"],
                      review_id=review_id, probe_submission_ref=run.task["submission"],
                      finding=finding, next=route, activity_id=activity.activity_id,
                      question_ref=activity.question_ref)


def decide(run, decision):
    state, task = run.state, run.task
    require(task["source"] and task["source"] == decision.source_ref
            and task["review"] == decision.prior_review_id, "请核对最新草稿和教师决定")
    probe = task["mode"] == "probe"
    require(decision.score is None or (not probe and state["score"] is None), "不能覆盖首次成绩")
    require(not probe or not decision.focus_item, "短题不能调整原卷起点")
    entries, qs = originals(run), questions(run)
    audit = run.get("diagnosis", task["source"])
    require(audit["submission_ref"] == task["submission"], "草稿与原件不符")
    if task["review"]:
        previous = run.get("decision", task["review"])
        require(previous["source_ref"] == decision.source_ref, "复核来源不一致")
        if decision.action == "accept":
            require(previous["action"] in ("hold", "clarify") and not task.get("corrected"),
                    "该草稿已有决定，请使用改判")
    review_id = uid()
    review = run.packet("review", review_id=review_id, reviewer_ref=run.actor,
                        at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        **decision.model_dump(exclude={"changes", "score", "focus_item"}))
    message = None
    if decision.action in ("accept", "correct"):
        verdicts = dict(task.get("verdicts", audit["verdicts"]))
        if decision.action == "accept":
            require(audit["status"] in ("ready", "blank"), "尚有待核事项，不可直接采纳")
            target = audit["focus"]
        else:
            task["corrected"] = True
            for key, new in decision.changes.items():
                require(key in entries and entries[key]["assistance"] != "none", "不可改写未测或空答")
                q = next(q for q in qs if q.item_id == key)
                require(q.shape == "multi" or new.conclusion != "partial", "单一结论不能部分正确")
                verdicts[key] = new.model_dump()
            target = decision.focus_item or focus(qs, entries, verdicts, run.plan.full_coverage)
        if not probe and decision.action == "correct" and decision.focus_item:
            # An independent item can be used without resolving other missing judgements.
            # Never turn a held item into a blank or allow an incomplete assessment to score.
            unresolved = {k for k, e in entries.items() if e["assistance"] != "none" and k not in verdicts}
            require(target not in unresolved and target in entries, "该起点尚无确认的分项依据")
            require(not unresolved or decision.score is None, "仍有待核项，不能写入首次成绩")
            qs = [q for q in qs if q.item_id not in unresolved]
        final = findings(qs, entries, verdicts)
        task["verdicts"] = verdicts
        if probe:
            message = result(run, review_id, final[qs[0].item_id])
        else:
            message = handoff(run, review_id, final, verdicts, target)
        if decision.score is not None:
            state["score"] = decision.score
            run.append("first_score", dict(review_id=review_id, score=decision.score,
                                           submission_ref=task["submission"]))
        run.append("confirmed", dict(review_id=review_id, findings=final,
                                     changes=decision.model_dump()["changes"]))
    elif decision.action == "clarify":
        require("clarify" in run.plan.activities, "尚无已审中性问题")

    if task["pending"]:
        state["closed"].append(task["pending"])
    # Corrections never erase what was shown or undo an existing graph.
    if state["stage"] == "guide":
        state["closed"].append(state["current"])
        state["stage"] = task["mode"]
        state["current"] = None
        if not probe:
            state["revision"] += 1
            state["handoff"] = None
    task.update(review=review_id, pending=None, clarification=decision.action == "clarify")
    run.append("decision", review, review_id)
    response = dict(review_id=review_id, ref=None)
    if message:
        ref = run.append(message["kind"], message, message["message_id"])
        task["pending"] = ref
        response["ref"] = wire("ref", message_id=ref)
    return response
