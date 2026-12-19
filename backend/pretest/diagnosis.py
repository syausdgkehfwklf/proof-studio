"""Build a single local request, verify evidence against the frozen submission, suggest a focus."""
from functools import lru_cache
import json
from pathlib import Path
import re

from .contracts import DRAFT, Held, Verdict, decode, require
from .math_checks import inspect_item, recompute


@lru_cache(maxsize=2)
def prompt(probe):
    source = Path(__file__).resolve().parents[2] / "docs/pretest/诊断系统提示词.md"
    blocks = re.findall(r"```text\n(.*?)\n```", source.read_text(encoding="utf8"), re.S)
    require(len(blocks) == 3, "提示词版本不完整")
    return blocks[0] + "\n\n" + blocks[2 if probe else 1]


def prepare(questions, entries, *, full, probe):
    rows = []
    keys, blocked = {}, {}
    for q in questions:
        if not q.selected:
            continue
        item = entries[q.item_id]
        if item["assistance"] == "none":
            continue
        if item["drawing"] is not None:
            blocked[q.item_id] = ["请教师查看原图"]
            continue
        answer = item["text"]
        require(answer.strip(), "缺少原件")
        if re.search(r"姓名[：:]|学号[：:]|电话[：:]|\d{11,}|\S+@\S+", answer):
            blocked[q.item_id] = ["请教师核实可能的身份信息"]
            continue
        key = f"i{len(rows)+1}"
        keys[key] = q.item_id
        rows.append(dict(key=key, shape=q.shape, question=q.question, criteria=q.criteria,
                         options=q.options, answer=answer, assistance=item["assistance"],
                         checks=recompute(q, answer)))
    packet = dict(v=DRAFT, kind="probe_input" if probe else "formal_input", items=rows)
    if not probe:
        packet["coverage"] = "full" if full and len(rows) == len(questions) else "part"
    return packet, keys, blocked


def judgment(entry, verdict):
    condition = entry["assistance"]
    if condition == "none":
        return "unanswered"
    if condition in ("helped", "unknown"):
        return condition
    if verdict["reason"] == "conflict":
        return "conflict"
    if verdict["reason"] == "sufficient":
        return "independent"
    return "difficulty" if "concept" in verdict["issues"] else "clarify"


def focus(questions, entries, verdicts, full):
    candidates = []
    for q in questions:
        if not q.selected:
            continue
        item = entries[q.item_id]
        if item["assistance"] != "none" and q.item_id not in verdicts:
            return "hold"
        if judgment(item, verdicts.get(q.item_id)) != "independent":
            candidates.append(q)
    if candidates:
        return min(candidates, key=lambda q: q.priority).item_id
    return "challenge" if full and all(q.selected for q in questions) else "hold"


def diagnose(model, questions, entries, *, full, probe):
    packet, keys, blocked = prepare(questions, entries, full=full, probe=probe)
    audit = dict(packet=packet if keys else None, keys=keys, blocked=blocked, verdicts={},
                 checks={}, focus="hold", draft=None, status="manual")
    if not keys:
        if not blocked and probe:
            audit.update(status="blank", focus=questions[0].item_id)
        return audit
    if model is None:
        audit.update(status="disabled")
        return audit
    try:
        # No automatic retry, switching, conversation history or calls to platform tools.
        raw = model(prompt(probe), json.dumps(packet, ensure_ascii=False))
    except Exception:
        audit.update(status="unavailable")
        return audit
    try:
        draft = decode(raw, probe)
        require([i.key for i in draft.items] == list(keys), "数量、编号或顺序不符")
    except (ValueError, TypeError, RecursionError):
        audit.update(status="invalid")
        return audit
    audit["draft"] = draft.model_dump()
    by_id = {q.item_id: q for q in questions}
    for item in draft.items:
        original = keys[item.key]
        row = entries[original]
        text = row["text"]
        offsets = [m.start() for m in re.finditer("(?=" + re.escape(item.quote) + ")", text)]
        if not offsets:
            blocked[original] = ["短引不在本项原答中"]
            continue
        if isinstance(item, Held):
            blocked[original] = [item.review]
            continue
        check = inspect_item(by_id[original], text, item, row["assistance"])
        check["quote_offsets"] = offsets
        if len(offsets) > 1:
            check["notes"].append("短引有多处，请对照原文确认")
        audit["checks"][original] = check
        if check["errors"]:
            blocked[original] = check["errors"]
            continue
        audit["verdicts"][original] = item.model_dump(include=set(Verdict.model_fields))
    target = focus(questions, entries, audit["verdicts"], full)
    if probe:
        target = questions[0].item_id if not blocked else "hold"
    else:
        proposed = keys.get(draft.focus, draft.focus)
        if proposed != target or draft.focus == "hold":
            audit["focus_warning"] = "起点与覆盖面、证据或优先顺序不符，或模型建议暂缓"
            target = "hold"
    audit.update(focus=target, status="review" if blocked or target == "hold" else "ready")
    return audit


UNCERTAINTY = {
    "unassessed": "本轮未选，不能推断。",
    "unanswered": "尚无可判断的作答。",
    "difficulty": "需在下一次尝试中核实。",
    "clarify": "需进一步解释依据。",
    "conflict": "需核实表态与依据的关系。",
    "helped": "尚缺撤去帮助后的独立说明。",
    "unknown": "尚需核实作答条件。",
    "independent": "",
}


def findings(questions, entries, verdicts):
    result = {}
    for q in questions:
        if not q.selected:
            j = "unassessed"
            fields = dict(evidence_id=None, assistance="none", conclusion=j, reason=j, basis="本轮未选。")
        else:
            row = entries[q.item_id]
            v = verdicts.get(q.item_id)
            require(row["assistance"] == "none" or v, "仍有待判项，须先纠正或暂缓")
            j = judgment(row, v)
            fields = dict(evidence_id=row["evidence_id"], assistance=row["assistance"],
                          conclusion=v["conclusion"] if v else "unstated",
                          reason=v["reason"] if v else "missing", basis=v["basis"] if v else "本次没有作答。")
        result[q.item_id] = dict(item_id=q.item_id, skill=q.skill, judgment=j,
                                 uncertainty=UNCERTAINTY[j], **fields)
    return result


def select_activity(plan, q, finding, verdict):
    j = finding["judgment"]
    if j == "difficulty":
        key = q.skill
    elif j == "clarify":
        key = next(k for k in ("calculation", "example", "gap", "missing") if k in verdict["issues"])
    elif j == "independent":
        key = "clarify"
    else:
        key = j
    return plan.activities.get(f"{key}-{q.skill}") or plan.activities.get(key)
