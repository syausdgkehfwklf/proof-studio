"""Run a terminal proof/1 task. Model responses never enter the generic dispatcher."""

import time
from uuid import uuid4

from fastapi import HTTPException

from .. import db
from . import checks, providers, sources, store
from .contracts import AGENT, Analysis, Receipt, Report, Resume
from .ingest import parse_candidate


def incomplete(report, step, reason, at=None):
    report.notes.append(reason)
    report.resume = Resume(step=step, at=at, reason=reason)
    return "partial"


def analyze(g, s, report, graphs, deadline):
    if not g.binding.providers:
        return incomplete(report, "T4", "本次未授权模型分析，保留本机材料。")
    answer = providers.request_analysis(g, s, deadline)
    if not answer.content:
        reason = {
            "timeout": "模型超时，接收和计费情况不明，停止自动调用。",
            "transport": "连接中断，接收和计费情况不明，停止自动调用。",
            "unavailable": "可用配置、授权、时间或事项预算不足，未继续调用。",
            "truncated": "输出达到上限，未使用截断内容。",
            "filtered": "服务未提供正文，请核对材料范围。",
            "empty": "模型未返回有效正文。",
        }.get(answer.status, "服务未返回可核对的完整结果，停止自动调用。")
        return incomplete(report, "T4", reason)
    try:
        draft, changes = parse_candidate(answer.content, s.packet)
    except (ValueError, RecursionError):
        return incomplete(report, "T5", "模型输出不符合证明消息规范，已隔离原始响应。")
    report.notes.extend(changes)
    inspection = checks.inspect(draft, s.packet, g.work.local_goal)
    report.notes.extend(inspection.notes)
    graphs.extend(inspection.graphs)
    if inspection.failure:
        report.resume = inspection.failure
        return "partial"
    report.analyses.append(
        Analysis(
            provider=answer.provider,
            trigger=answer.trigger,
            prompt=providers.PROMPT_VERSION,
            draft=draft,
            checks=inspection.summary,
        )
    )
    report.notes.append(
        "已核对结构与可定位的依据。定理适用性、一般推理和教学建议仍须教师复核。"
    )
    for issue in draft.issues:
        if issue.kind in {"missing", "ambiguous", "conflict"}:
            report.resume = Resume(
                step="T6", at=issue.at, reason="请核对条件、符号或冲突的依据。"
            )
            return "clarify"
    if inspection.summary.math == "incomplete":
        return incomplete(report, "T7", "分析尚未达到完整目标，请核对未解决项。")
    return "review"


def compare_prior(con, g, report):
    """Only compare after independent generation. Never copy a prior answer into a packet."""
    if not report.analyses:
        return
    other = con.execute(
        """SELECT a.id,a.report->'analyses'->0->'draft' AS draft FROM proof_artifacts a
        JOIN proof_requests r ON r.id=a.request_id
        WHERE r.matter=%s AND r.owner_id=%s AND NOT r.revoked AND r.expires>clock_timestamp()
        AND jsonb_array_length(a.report->'analyses')>0 ORDER BY a.created DESC LIMIT 1""",
        (g.binding.matter_id, g.access.owner),
    ).fetchone()
    if not other:
        return
    current = report.analyses[0].draft.model_dump()
    diff = [
        label
        for key, label in (
            ("case", "输入分类"),
            ("paths", "证明路径"),
            ("issues", "问题诊断"),
        )
        if current[key] != other["draft"][key]
    ]
    report.notes.append(
        "同一事项已有审阅件 "
        + other["id"]
        + "。"
        + (
            "请分别复核差异项 " + "、".join(diff) + "。"
            if diff
            else "两份候选一致，仍须教师核验。"
        )
    )


def review(g, s, deadline):
    b = g.binding
    if s.outcome in {"closed", "missing"}:
        return (
            Receipt(
                v=b.v, request_id=b.request_id, outcome=s.outcome, artifact_id=None
            ),
            None,
            [],
        )
    graphs = [s.graph] if s.graph else []
    report = Report(
        v=b.v,
        request_id=b.request_id,
        artifact_id=uuid4().hex,
        evidence=s.evidence,
        analyses=[],
        notes=s.notes,
        resume=None,
    )
    if s.outcome:
        outcome = s.outcome
        if outcome in {"partial", "clarify"}:
            report.resume = Resume(step="T3", at=b.node, reason=s.notes[-1])
    else:
        outcome = analyze(g, s, report, graphs, deadline)
    receipt = Receipt(
        v=b.v, request_id=b.request_id, outcome=outcome, artifact_id=report.artifact_id
    )
    return receipt, report, graphs


def closed_response(b):
    # No historical row or artifact id on changed authorization.
    return {
        "task_id": b.task_id,
        "status": "done",
        "result": store.closed(b).model_dump_json(),
        "citations": [],
        "next_action": "finish",
    }


def run(task, parent, sender, deadline, access):
    with db.connect() as con:
        g = store.bind_task(con, task, access, sender, parent)
        b = g.binding
        if not store.active(con, g, executing=False):
            return closed_response(b)
        old = store.start_task(con, task, g)
        if old:
            if (
                old["status"] == "done"
                and b.purpose == "hint"
                and sources.project_hint(con, b).model_dump_json() != old["result"]
            ):
                return closed_response(b)
            if old["status"] == "done" and not store.artifact_current(con, g):
                return closed_response(b)
            return old
        store.validate_route(con, sender, parent, executing=True)

    try:
        if b.purpose == "hint":
            with db.connect() as con:
                hint = (
                    sources.project_hint(con, b)
                    if store.active(con, g)
                    else store.closed(b)
                )
                return store.deliver(con, g, hint)
        s = sources.read_source(g)
        receipt, report, graphs = review(g, s, deadline)
        with db.connect() as con:
            if not store.active(con, g) or not sources.current(con, b, s):
                return store.deliver(con, g, store.closed(b))
            if time.monotonic() >= deadline:
                raise HTTPException(504, "证明任务已超时")
            if report:
                compare_prior(con, g, report)
                # Revalidate the final assembled object, including all appended fields.
                report = Report.model_validate(report.model_dump())
            return store.deliver(con, g, receipt, report, graphs, s)
    except Exception as exc:  # noqa: BLE001 - terminate the task without copying provider errors
        timeout = isinstance(exc, HTTPException) and exc.status_code == 504
        message = "证明任务已超时" if timeout else "证明任务未完成，请检查服务与授权。"
        db.one(
            """UPDATE tasks SET status='failed',error=%s,finished=now(),next_action='review'
                  WHERE task_id=%s AND receiver=%s AND status='running' RETURNING task_id""",
            (message, b.task_id, AGENT),
        )
        raise HTTPException(504 if timeout else 500, message) from None
