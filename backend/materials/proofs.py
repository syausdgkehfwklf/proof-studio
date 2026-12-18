"""Submit anchored tasks through the existing proof/1 collaboration protocol."""

from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import collaboration, db
from ..proof import store
from ..proof.contracts import Binding, Work


def targets(rows):
    attached = {
        r["data"]["basis"][0]
        for r in rows.values()
        if r["data"]["kind"] == "证明" and r["data"]["basis"]
    }
    return {
        k
        for k, r in rows.items()
        if r["data"]["kind"] == "证明"
        or (
            r["data"]["kind"] in {"推论", "命题", "定理", "引理", "性质"}
            and k not in attached
        )
    }


def dispatch(v, row, task_id):
    access = store.Access("material-review", v["course"], "review", "review")
    binding = Binding(
        v="proof/1",
        kind="binding",
        request_id=uuid4().hex,
        task_id=task_id,
        matter_id=uuid4().hex,
        course=v["course"],
        material=v["material"],
        version=v["id"],
        revision=v["revision"],
        topic=row["topic"],
        node=row["code"],
        level=None,
        audience="review",
        stage="review",
        purpose="analyze",
        providers=[],
    )
    receipt = collaboration.request_proof(
        uuid4().hex, "relay", binding, access, Work(), call_limit=0
    )
    if receipt.outcome != "review" or not receipt.artifact_id:
        raise ValueError("原文或授权需要复核")
    graphs = store.read_artifact(receipt.artifact_id, access)["graphs"]
    if not graphs or graphs[0]["kind"] != "course-review":
        raise ValueError("未返回证明分析")
    return receipt.artifact_id, graphs[0]


def run_tasks(version, only=None):
    from ..course_store import entries

    with db.connect() as con:
        v = con.execute("SELECT * FROM kb_versions WHERE id=%s", (version,)).fetchone()
        if not v or v["state"] != "draft" or not v["origin"].get("import_id"):
            raise HTTPException(409, "请选择整章草稿")
        rows = entries(con, version)
        wanted = targets(rows)
        if only and only not in wanted:
            raise ValueError("请选择待分析的命题或证明")
    for key, row in rows.items():
        if key not in wanted or (only and only != key):
            continue
        with db.connect() as con:
            if not con.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s),hashtext(%s)) ok",
                (f"{db.SCHEMA}:proof:{version}", key),
            ).fetchone()["ok"]:
                continue
            existing = con.execute(
                "SELECT * FROM material_proofs WHERE version=%s AND code=%s",
                (version, key),
            ).fetchone()
            if existing and (
                not only
                or (existing["status"] == "ready" and row["verification"] != "待核验")
            ):
                continue
            prior = con.execute(
                """SELECT p.* FROM material_proofs p JOIN kb_entries e USING(version,code)
                 JOIN kb_versions v ON v.id=p.version WHERE e.code=%s AND e.content_hash=%s
                 AND v.course=%s AND v.material=%s AND p.status='ready' AND v.revision<%s
                 AND v.origin->>'pipeline'='2' AND v.state<>'withdrawn' ORDER BY v.revision DESC LIMIT 1""",
                (key, row["content_hash"], v["course"], v["material"], v["revision"]),
            ).fetchone()
            task, reason, artifact, graph, reused = None, None, None, None, None
            if prior and not only:
                task, artifact, reused = (
                    prior["task"],
                    prior["artifact"],
                    prior["version"],
                )
                graph = dict(prior["graph"], version=version)
            else:
                task = uuid4().hex
                try:
                    artifact, graph = dispatch(v, row, task)
                except Exception as exc:  # noqa: BLE001 - isolate one failed task
                    reason = f"证明分析未完成（{type(exc).__name__}），请检查资料定位、协作角色和疑点后重试。"
            con.execute(
                """INSERT INTO material_proofs AS p(version,code,task,artifact,status,graph,reason,reused_from)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(version,code) DO UPDATE SET
                task=excluded.task,artifact=excluded.artifact,status=excluded.status,graph=excluded.graph,
                reason=excluded.reason,reused_from=NULL,attempts=p.attempts+1""",
                (
                    version,
                    key,
                    task,
                    artifact,
                    "ready" if graph else "failed",
                    Jsonb(graph) if graph else None,
                    reason,
                    reused,
                ),
            )
    return db.all_rows(
        "SELECT code,status,reused_from FROM material_proofs WHERE version=%s ORDER BY code",
        (version,),
    )
