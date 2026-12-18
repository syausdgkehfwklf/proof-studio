"""T1 and T9. The issuer is an internal platform function, never a client endpoint."""

from contextlib import nullcontext
from dataclasses import dataclass

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import db
from ..course_store import fingerprint
from .contracts import AGENT, Binding, Closed, Receipt, Report, Request, Work, decode


@dataclass(frozen=True)
class Access:
    """Authenticated server context, supplied independently of the v1 task."""

    owner: str
    course: str
    audience: str
    stage: str


@dataclass(frozen=True)
class Grant:
    binding: Binding
    work: Work
    access: Access
    sender: str
    parent: str | None
    signature: str


def denied():
    raise HTTPException(403, "无权使用此证明请求")


def check_owner(access, b):
    if not isinstance(access, Access) or not access.owner or access.course != b.course:
        denied()


def validate_route(con, sender, parent, *, executing):
    if not parent:
        if sender != "console":
            denied()
        return
    chain = con.execute(
        """SELECT t.receiver,t.status,a.delegates,a.enabled FROM tasks t
        JOIN agents a ON t.receiver=a.id WHERE t.task_id=%s FOR SHARE""",
        (parent,),
    ).fetchone()
    if (
        not chain
        or chain["receiver"] != sender
        or not chain["enabled"]
        or AGENT not in chain["delegates"]
        or sender == AGENT
        or (executing and chain["status"] != "running")
    ):
        denied()


def edition(con, b):
    return con.execute(
        """SELECT digest,manifest,state FROM kb_versions WHERE id=%s AND revision=%s
        AND course=%s AND material=%s FOR SHARE""",
        (b.version, b.revision, b.course, b.material),
    ).fetchone()


def task_for(b, parent):
    """The same opaque envelope is required for a fresh task and an authorized replay."""
    from ..collaboration import Task

    return Task(
        task_id=b.task_id,
        receiver=AGENT,
        task_type="collaborate" if parent else "debug",
        input=Request(v=b.v, request_id=b.request_id).model_dump_json(),
        context={"topic": b.topic, "student_id": None},
    )


def issue(
    binding: Binding,
    access: Access,
    work: Work | None = None,
    *,
    sender="console",
    parent=None,
    ttl=3600,
    call_limit=0,
    connection=None,
):
    """Trusted issuance. The caller supplies stable server IDs and a per-matter cap."""
    b = Binding.model_validate(binding.model_dump())
    w = Work.model_validate(work.model_dump()) if work else Work()
    check_owner(access, b)
    if (
        (access.audience, access.stage) != (b.audience, b.stage)
        or type(ttl) is not int
        or ttl <= 0
        or type(call_limit) is not int
        or call_limit not in (0, 1, 2)
        or w.teacher_supplement != (b.purpose == "supplement")
    ):
        denied()
    if (
        b.purpose == "hint"
        and w != Work()
        or b.purpose == "original"
        and (w.packet or not (w.query or b.node))
        or b.purpose == "supplement"
        and not w.packet
        or b.purpose == "analyze"
        and not (w.packet or b.node)
        or w.exercise == b.material
        or not w.packet
        and (w.export_codes or w.local_goal or b.providers)
    ):
        raise HTTPException(422, "请核对证明目标、材料和用途")
    task = task_for(b, parent)
    raw_b, raw_w = b.model_dump(), w.model_dump()
    # A narrower focus may be requested for a supplement. Never change the
    # original exercise, goal or course to gain a fresh budget on the same id.
    scope_hash = fingerprint(
        [
            access.owner,
            b.course,
            b.material,
            b.version,
            b.revision,
            b.topic,
            w.exercise,
            w.exercise_revision,
            w.packet.objective if w.packet else None,
            [f.model_dump() for f in w.packet.facts] if w.packet else [],
        ]
    )
    with nullcontext(connection) if connection is not None else db.connect() as con:
        validate_route(con, sender, parent, executing=True)
        v = edition(con, b)
        if not v or v["state"] == "withdrawn":
            denied()
        digest = fingerprint([v["digest"], v["manifest"]])
        signature = fingerprint(
            [raw_b, raw_w, access.owner, sender, parent, digest, call_limit]
        )
        con.execute(
            """INSERT INTO proof_matters(id,scope_hash,call_limit)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",
            (b.matter_id, scope_hash, call_limit),
        )
        m = con.execute(
            "SELECT * FROM proof_matters WHERE id=%s FOR UPDATE", (b.matter_id,)
        ).fetchone()
        if (m["scope_hash"], m["call_limit"]) != (scope_hash, call_limit):
            raise HTTPException(409, "事项范围或预算不符")
        made = con.execute(
            """INSERT INTO proof_requests
            (id,task_id,matter,owner_id,sender,parent_id,version,edition_hash,binding,work,signature,expires)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now()+%s*interval '1 second')
            ON CONFLICT DO NOTHING""",
            (
                b.request_id,
                b.task_id,
                b.matter_id,
                access.owner,
                sender,
                parent,
                b.version,
                digest,
                Jsonb(raw_b),
                Jsonb(raw_w),
                signature,
                ttl,
            ),
        )
        if (
            not made.rowcount
            and not con.execute(
                "SELECT 1 FROM proof_requests WHERE id=%s AND signature=%s",
                (b.request_id, signature),
            ).fetchone()
        ):
            raise HTTPException(409, "请求或任务编号冲突")
    return task


def revoke(request_id):
    """For the trusted issuer on withdrawal or a change of classroom phase."""
    db.one(
        "UPDATE proof_requests SET revoked=true WHERE id=%s RETURNING id", (request_id,)
    )


def bind_task(con, task, access, sender, parent):
    if not isinstance(access, Access):
        denied()
    try:
        request = Request.model_validate(decode(task.input))
    except (ValueError, RecursionError):
        raise HTTPException(422, "证明任务只能提交请求编号") from None
    if (
        task.receiver != AGENT
        or task.route
        or task.context.student_id
        or not task.context.topic
    ):
        raise HTTPException(422, "证明任务必须位于末端且隔离学生上下文")
    row = con.execute(
        """SELECT * FROM proof_requests WHERE id=%s AND owner_id=%s FOR SHARE""",
        (request.request_id, access.owner),
    ).fetchone()
    if not row or (row["sender"], row["parent_id"]) != (sender, parent):
        denied()
    b = Binding.model_validate(row["binding"])
    check_owner(access, b)
    if (
        task.task_id != b.task_id
        or task.context.topic != b.topic
        or task.task_type != ("collaborate" if parent else "debug")
    ):
        raise HTTPException(409, "任务与授权范围不一致")
    return Grant(
        b, Work.model_validate(row["work"]), access, sender, parent, row["signature"]
    )


def active(con, g, *, executing=True, reading=False):
    """Re-read under a lock for each send, delivery, replay and artifact read."""
    b = g.binding
    row = con.execute(
        """SELECT r.edition_hash,m.call_limit FROM proof_requests r
        JOIN proof_matters m ON m.id=r.matter
        WHERE r.id=%s AND r.signature=%s AND NOT r.revoked
        AND r.expires>clock_timestamp() FOR SHARE OF r""",
        (b.request_id, g.signature),
    ).fetchone()
    if not row:
        return False
    snapshot = fingerprint(
        [
            b.model_dump(),
            g.work.model_dump(),
            g.access.owner,
            g.sender,
            g.parent,
            row["edition_hash"],
            row["call_limit"],
        ]
    )
    if snapshot != g.signature:
        return False
    if not reading and (g.access.audience, g.access.stage) != (b.audience, b.stage):
        return False
    validate_route(con, g.sender, g.parent, executing=executing)
    agent = con.execute(
        "SELECT enabled FROM agents WHERE id=%s FOR SHARE", (AGENT,)
    ).fetchone()
    v = edition(con, b)
    return bool(
        agent
        and agent["enabled"]
        and v
        and v["state"] != "withdrawn"
        and (b.audience == "review" or v["state"] in ("live", "superseded"))
        and fingerprint([v["digest"], v["manifest"]]) == row["edition_hash"]
    )


def closed(b):
    if b.purpose == "hint":
        return Closed()
    return Receipt(v=b.v, request_id=b.request_id, outcome="closed", artifact_id=None)


def start_task(con, task, g):
    signature = fingerprint([task.model_dump(), g.sender, g.parent, g.signature])
    row = con.execute(
        """INSERT INTO tasks(task_id,parent_task_id,sender,receiver,task_type,context,input,status,signature,revision)
        SELECT %s,%s,%s,id,%s,%s,%s,'running',%s,revision FROM agents WHERE id=%s AND enabled
        ON CONFLICT DO NOTHING RETURNING task_id""",
        (
            task.task_id,
            g.parent,
            g.sender,
            task.task_type,
            Jsonb(task.context.model_dump()),
            task.input,
            signature,
            AGENT,
        ),
    ).fetchone()
    if row:
        return None
    old = con.execute(
        "SELECT * FROM tasks WHERE task_id=%s", (task.task_id,)
    ).fetchone()
    if not old or old["signature"] != signature or old["receiver"] != AGENT:
        raise HTTPException(409, "任务编号已占用或证明角色未启用")
    return old


def deliver(con, g, result, report=None, graphs=None, sources=None):
    if report:
        anchors = [
            {k: a[k] for k in ("page", "label", "start", "end")}
            | {"hash": db.fingerprint(a["raw"])}
            for a in sources.anchors
        ]
        con.execute(
            """INSERT INTO proof_artifacts(id,request_id,report,graphs,source_node,anchors)
            VALUES(%s,%s,%s,%s,%s,%s)""",
            (
                report.artifact_id,
                g.binding.request_id,
                Jsonb(report.model_dump()),
                Jsonb(graphs or []),
                sources.root,
                Jsonb(anchors),
            ),
        )
    row = con.execute(
        """UPDATE tasks SET result=%s,status='done',finished=now(),next_action=%s
        WHERE task_id=%s AND receiver=%s AND status='running' RETURNING *""",
        (
            result.model_dump_json(),
            "return" if g.parent else "finish",
            g.binding.task_id,
            AGENT,
        ),
    ).fetchone()
    if not row:
        raise HTTPException(409, "任务已中止")
    return row


def artifact_current(con, g):
    from .sources import Sources, current

    row = con.execute(
        "SELECT source_node,anchors FROM proof_artifacts WHERE request_id=%s",
        (g.binding.request_id,),
    ).fetchone()
    return not row or current(
        con, g.binding, Sources(root=row["source_node"], anchors=row["anchors"])
    )


def read_artifact(artifact_id, access):
    """Only the owner in an authenticated review session may read an artifact."""
    if not isinstance(access, Access) or (access.audience, access.stage) != (
        "review",
        "review",
    ):
        denied()
    with db.connect() as con:
        row = con.execute(
            """SELECT r.* FROM proof_requests r JOIN proof_artifacts a ON a.request_id=r.id
            WHERE a.id=%s AND r.owner_id=%s FOR SHARE OF r""",
            (artifact_id, access.owner),
        ).fetchone()
        if not row:
            denied()
        b = Binding.model_validate(row["binding"])
        check_owner(access, b)
        g = Grant(
            b,
            Work.model_validate(row["work"]),
            access,
            row["sender"],
            row["parent_id"],
            row["signature"],
        )
        if (
            b.audience == "guide"
            or not active(con, g, executing=False, reading=True)
            or not artifact_current(con, g)
        ):
            denied()
        saved = con.execute(
            "SELECT report,graphs FROM proof_artifacts WHERE id=%s", (artifact_id,)
        ).fetchone()
        report = Report.model_validate(saved["report"])
        if report.request_id != b.request_id or report.artifact_id != artifact_id:
            denied()
        return {"report": report.model_dump(), "graphs": saved["graphs"]}
