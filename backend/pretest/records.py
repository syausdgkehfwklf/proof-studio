"""Private evidence, answer provenance and task validation. All writes use the caller's transaction."""
from .contracts import require
from .repository import uid


def active_probe(run):
    state = run.state
    request = run.get("probe_request", state["request"])
    checkpoint = run.get("checkpoint", state["checkpoint"])
    require(request["checkpoint_id"] == checkpoint["checkpoint_id"] == state["checkpoint"]
            and request["checkpoint_revision"] == state["revision"] == checkpoint["checkpoint_revision"]
            and request["guide_task_id"] == state["guide_task"] == checkpoint["guide_task_id"]
            and request["handoff_id"] == state["handoff"]
            and request["task_id"] == run.task["task_id"], "请求与当前断点不符")
    for p in run.plan.probes:
        if p.pool == request["question_scope_ref"] and p.node_id == checkpoint["node_id"]:
            require(p.item.skill == request["skill"], "待核能力不符")
            return p
    require(False, "没有匹配的已审短题")


def questions(run):
    return [active_probe(run).item] if run.task["mode"] == "probe" else run.plan.questions


def check_open(run, task_id):
    task = run.task
    require(task_id == task["task_id"] and run.state["stage"] == task["mode"]
            and not task["submission"], "任务已结束、已收卷或编号不符")
    return [q for q in questions(run) if q.selected]


def evidence(run, origin, ref, item_id, text, drawing=None, help_record=None):
    condition = help_record["condition"] if help_record else "independent"
    fields = {}
    if text.strip():
        # Preserve exact contiguous text, even for long initial whitespace.
        excerpt = text.lstrip()[:200]
    else:
        excerpt = ""
        if drawing:
            fields["anchor_ref"] = run.append("anchor", dict(origin_ref=ref, item_id=item_id))
        else:
            condition = "none"
    body = run.packet("evidence", evidence_id=uid(), origin=origin, origin_ref=ref,
                      item_id=item_id, assistance=condition, excerpt=excerpt,
                      help_ref=help_record["help_ref"] if condition == "helped" else None, **fields)
    run.append("evidence", body, body["evidence_id"])
    return body


def mark_help(run, help_event):
    available = check_open(run, help_event.task_id)
    before = help_event.before
    require(before.item_id in {q.item_id for q in available}, "不在当前任务")
    previous = run.task["help"].get(before.item_id)
    prior_id = run.append("before_help", before.model_dump())
    event = evidence(run, run.task["mode"], prior_id, before.item_id,
                     before.text, before.drawing, previous)
    ref = run.append("help", dict(note=help_event.note, condition=help_event.condition,
                                  before_evidence=event["evidence_id"], task_id=help_event.task_id,
                                  previous=previous))
    condition = help_event.condition
    if previous and previous["condition"] == "helped":
        condition = "helped"
    run.task["help"][before.item_id] = dict(help_ref=ref, condition=condition)
    return {"help_ref": ref}


def submit(run, submission):
    selected = check_open(run, submission.task_id)
    indexed = {a.item_id: a for a in submission.answers}
    require(len(indexed) == len(submission.answers) and set(indexed) == {q.item_id for q in selected},
            "请核对当前应答项，不得重复、遗漏或添加其他题目")
    task = run.task
    ref = uid()
    entries = {}
    for q in selected:
        answer = indexed[q.item_id]
        require(not q.required or answer.text.strip() or answer.drawing, "请填写必答项或说明卡点")
        ev = evidence(run, task["mode"], ref, q.item_id, answer.text, answer.drawing,
                      task["help"].get(q.item_id))
        entries[q.item_id] = dict(**answer.model_dump(), evidence_id=ev["evidence_id"],
                                  assistance=ev["assistance"])
    require(task["mode"] == "probe" or any(x["assistance"] != "none" for x in entries.values()),
            "正式前测不能整卷空白")
    run.append("submission", dict(task_id=task["task_id"], request_id=run.state["request"],
                                  mode=task["mode"], entries=entries), ref)
    task["submission"] = ref
    return dict(task_id=task["task_id"], submitted=True)


def originals(run):
    task = run.task
    ref = task["submission"]
    saved = run.get("submission", ref)
    require(saved["task_id"] == task["task_id"] and saved["mode"] == task["mode"]
            and saved["request_id"] == run.state["request"], "提交范围不符")
    entries = saved["entries"]
    require(set(entries) == {q.item_id for q in questions(run) if q.selected}, "原件不完整")
    for item_id, answer in entries.items():
        ev = run.get("evidence", answer["evidence_id"])
        require(ev["origin_ref"] == ref and ev["item_id"] == item_id
                and ev["origin"] == task["mode"] and ev["assistance"] == answer["assistance"]
                and ev["excerpt"] in answer["text"], "证据与原件不符")
        if ev["help_ref"]:
            run.get("help", ev["help_ref"])
        if ev.get("anchor_ref"):
            run.get("anchor", ev["anchor_ref"])
    return entries
