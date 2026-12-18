"""Step 2.1.15. Local, zero-budget W4 handoff. Run only in a standalone process."""

import argparse
import json
from dataclasses import replace
from hashlib import sha256
from unittest.mock import patch

from fastapi import HTTPException

from backend import collaboration, db, main, models
from backend.proof import providers, registry, store
from backend.proof.contracts import AGENT, PRIMARY, Binding, Draft, Work
from evaluation import proof_trial as trial

PARENT = "proof-2115-relay"
ACCESS = store.Access("local-proof-2115", "math", "review", "review")
ARCHIVE_SHA256 = "f86aa23591ba36392fa744adb99e4e51ce839b477f01bf15af98903d8dc0264d"


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def expect_http(code, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except HTTPException as exc:
        if exc.status_code == code:
            return
        raise
    raise RuntimeError(f"未按预期拒绝请求，预期 HTTP {code}")


def block_model(*args, **kwargs):
    raise RuntimeError("存档联调禁止访问模型")


def materials():
    raw = (trial.V4_RESULTS / f"W4-{PRIMARY}.json").read_bytes()
    require(sha256(raw).hexdigest() == ARCHIVE_SHA256, "原始 W4 存档指纹不符")
    row = json.loads(raw)
    require(row["prompt_version"] == providers.PROMPT_VERSION, "提示词版本与存档不符")
    version = db.one(
        """SELECT v.id,v.revision,e.topic FROM kb_versions v JOIN kb_entries e ON v.id=e.version
           WHERE v.course='math' AND v.material='chapter-01' AND v.revision=1
           AND v.state<>'withdrawn' AND e.code='F'"""
    )
    require(
        version and version["topic"] == "素数有无穷多个",
        "请核对第一章第一版的证明节点 F",
    )
    binding = Binding(
        v="proof/1",
        kind="binding",
        request_id="proof-2115-request",
        task_id="proof-2115-W4",
        matter_id="proof-2115-matter",
        course=ACCESS.course,
        material="chapter-01",
        version=version["id"],
        revision=version["revision"],
        topic=version["topic"],
        node="F",
        level=None,
        purpose="analyze",
        audience="review",
        stage="review",
        providers=[PRIMARY],
    )
    work = Work(packet=trial.material("W4"), exercise="archive-W4-v4", local_goal=True)
    return binding, work, row["answer"]


def inspect_trace(binding):
    rows = db.all_rows(
        """SELECT task_id,parent_task_id,sender,receiver,status,revision,next_action,
                  student_id IS NULL AND context->>'student_id' IS NULL AS isolated
           FROM tasks WHERE task_id=%s OR parent_task_id=%s ORDER BY parent_task_id NULLS FIRST""",
        (PARENT, PARENT),
    )
    require(len(rows) == 2, "应仅有一个父任务和一个子任务")
    parent, child = rows
    require(
        parent["sender"] == "console"
        and parent["receiver"] == registry.RELAY
        and parent["next_action"] == "finish"
        and child["sender"] == registry.RELAY
        and child["task_id"] == binding.task_id
        and child["parent_task_id"] == PARENT
        and child["receiver"] == AGENT
        and child["next_action"] == "return"
        and all(t["status"] == "done" and t["isolated"] for t in rows),
        "任务链、执行状态或学生隔离不符",
    )
    task_ids = [PARENT, binding.task_id]
    counts = db.one(
        """SELECT
         (SELECT count(*) FROM proof_requests WHERE parent_id=%s) AS requests,
         (SELECT count(*) FROM proof_artifacts WHERE request_id=%s) AS artifacts,
         (SELECT count(*) FROM proof_attempts WHERE matter=%s) AS attempts,
         (SELECT count(*) FROM model_calls WHERE task_id=ANY(%s)) AS calls,
         (SELECT count(*) FROM interactions WHERE task_id=ANY(%s)) AS interactions,
         (SELECT count(*) FROM evaluations WHERE task_id=ANY(%s)) AS evaluations""",
        (
            PARENT,
            binding.request_id,
            binding.matter_id,
            task_ids,
            task_ids,
            task_ids,
        ),
    )
    require(
        counts
        == {
            "requests": 1,
            "artifacts": 1,
            "attempts": 0,
            "calls": 0,
            "interactions": 0,
            "evaluations": 0,
        },
        "重复落库或出现意外调用、学习记录",
    )
    return {"tasks": rows, "counts": counts}


def exercise():
    b, work, answer = materials()
    with db.connect() as con:
        installed = registry.register(con)
        require(not registry.register(con), "重复注册生成了额外版本")
    calls = []

    def archived(grant, source, _deadline):
        require(
            grant.binding == b and grant.work == work and source.root == "F",
            "模型材料或课程依据与演练不符",
        )
        trial.check_payload(
            "W4",
            PRIMARY,
            providers.prompts()[0],
            source.packet.model_dump_json(),
            v4=True,
        )
        calls.append(b.request_id)
        source.notes.append("本机协作验收使用第四版 W4 存档答卷，未调用外部模型。")
        return providers.Answer(PRIMARY, "primary", "done", answer)

    args = (PARENT, registry.RELAY, b, ACCESS, work)
    # No credentials are read. The real provider also cannot reserve a call at limit zero.
    with (
        patch.object(providers, "request_analysis", archived),
        patch.object(models, "invoke", block_model),
        patch.object(models, "remote_chat", block_model),
    ):
        receipt = collaboration.request_proof(*args, call_limit=0)
        require(
            receipt.outcome == "review",
            "未生成可供审阅的回执，请检查原任务或授权有效期",
        )
        duplicate = collaboration.request_proof(*args, call_limit=0)
        require(receipt == duplicate and len(calls) <= 1, "重复请求未复用回执")
        expect_http(
            409,
            collaboration.request_proof,
            *args[:-1],
            work.model_copy(update={"local_goal": False}),
            call_limit=0,
        )
        expect_http(403, collaboration.request_proof, PARENT, "lookup", b, ACCESS, work)
        expect_http(403, collaboration.run, store.task_for(b, PARENT))
        expect_http(
            403,
            collaboration.run,
            collaboration.Task(
                task_id="proof-2115-forged",
                receiver=registry.RELAY,
                task_type="collaborate",
                input="普通调试",
                route=[AGENT],
            ),
        )
        for other in (
            replace(ACCESS, owner="other"),
            replace(ACCESS, course="other"),
            replace(ACCESS, audience="guide", stage="guided"),
        ):
            expect_http(403, store.read_artifact, receipt.artifact_id, other)
        saved = store.read_artifact(receipt.artifact_id, ACCESS)

    report = saved["report"]
    (analysis,) = report["analyses"]
    (graph,) = saved["graphs"]
    original = Draft.model_validate_json(answer)
    pages = sorted(
        {item["page"] for item in report["evidence"] if item["page"] is not None}
    )
    require(
        report["verification"] == "待核验"
        and 15 in pages
        and analysis["draft"] == original.model_dump()
        and analysis["checks"]["graph"] == "consistent"
        and analysis["checks"]["math"] == "review"
        and graph["end"] == "n7"
        and graph["predecessors"] == {n.id: n.deps for n in original.paths[0].nodes},
        "待核验状态、证明图或课件依据不符",
    )
    public = main.trace(PARENT)
    require(
        len(public) == 1
        and public[0]["task_id"] == PARENT
        and not any(
            secret in str(public)
            for secret in (
                b.task_id,
                b.request_id,
                receipt.artifact_id,
                work.packet.objective,
                "q∣P",
            )
        ),
        "普通任务历史出现私有证明信息",
    )
    return inspect_trace(b) | {
        "new_registration": installed,
        "archive_reads_in_provider": len(calls),
        "outcome": receipt.outcome,
        "verification": report["verification"],
        "pages": pages,
        "nodes": len(graph["predecessors"]),
        "end": graph["end"],
        "same_receipt": True,
        "access_checks": "passed",
    }


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="在本机注册并执行一次零预算联调"
    )
    args = parser.parse_args()
    require(not db.URL and db.SCHEMA == "teaching", "只允许使用项目自带的本机数据库")
    if args.run:
        result = exercise()
    else:
        result = inspect_trace(materials()[0])
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli()
