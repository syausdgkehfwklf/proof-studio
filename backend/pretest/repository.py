"""Transactions for a teacher-approved simulation. No default DSN or automatic migration."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from .contracts import Access, ID, Plan, Rejected, Scope, VERSION, require


def initialize(connect):
    with connect() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


def uid():
    return uuid4().hex


def wire(kind, **fields):
    return {"v": VERSION, "kind": kind, **fields}


def fingerprint(obj):
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    require(r"\u0000" not in data, "材料含空字符")
    return sha256(data.encode("utf-8")).hexdigest()


identifier = TypeAdapter(ID)


def new_task(mode):
    return dict(mode=mode, task_id=uid(), submission=None, source=None, claim=None,
                review=None, pending=None, help={})


class Run:
    def __init__(self, db, access, row):
        self.db = db
        self.actor = access.actor
        self.role = access.role
        self.scope_id = access.scope.scope_id
        self.plan = Plan.model_validate(row["plan"])
        self.state = row["state"]

    @property
    def task(self):
        # Starting or abandoning a probe can replace the current task in this transaction.
        return self.state["task"]

    def packet(self, kind, **fields):
        return wire(kind, scope_id=self.scope_id, **fields)

    def append(self, kind, body, key=None):
        key = key or uid()
        self.db.execute(
            "INSERT INTO pretest_sim.records(scope_id,record_id,category,actor,body) "
            "VALUES (%s,%s,%s,%s,%s)", (self.scope_id, key, kind, self.actor, Jsonb(body)))
        return key

    def get(self, kind, key):
        row = self.db.execute(
            "SELECT body FROM pretest_sim.records WHERE scope_id=%s AND record_id=%s AND category=%s",
            (self.scope_id, key, kind)).fetchone()
        require(row is not None, "原件不存在或类型不符")
        return row["body"]

    def history(self):
        return self.db.execute(
            "SELECT record_id,category,actor,created_at,body FROM pretest_sim.records "
            "WHERE scope_id=%s ORDER BY seq", (self.scope_id,)).fetchall()

    def operate(self, op_id, action, payload, apply):
        identifier.validate_python(op_id)
        sig = fingerprint([self.actor, self.role, action, payload])
        row = self.db.execute(
            "SELECT signature,result FROM pretest_sim.operations WHERE scope_id=%s AND op_id=%s",
            (self.scope_id, op_id)).fetchone()
        if row:
            require(row["signature"] == sig, "同一操作编号的内容或主体不同")
            return row["result"]
        result = apply()
        self.db.execute(
            "INSERT INTO pretest_sim.operations(scope_id,op_id,signature,result) VALUES (%s,%s,%s,%s)",
            (self.scope_id, op_id, sig, Jsonb(result)))
        return result


class Repository:
    def __init__(self, connect):
        # Factory must supply independent transactional connections with dict_row.
        self.connect = connect

    def open(self, scope: Scope, plan: Plan, teacher_id, guide_id, expires_at: datetime):
        for actor in (teacher_id, guide_id):
            identifier.validate_python(actor)
        require(len({teacher_id, guide_id, scope.learner_ref}) == 3, "身份须分离")
        require(expires_at.tzinfo and expires_at > datetime.now(timezone.utc), "有效期不符")
        data = scope.model_dump()
        frozen = Plan.model_validate(plan.model_dump()).model_dump()
        require(data["mode"] == "simulation", "只允许模拟")
        state = dict(status="active", task=new_task("formal"), stage="formal", score=None,
                     revision=0, guide_task=uid(), handoff=None, current=None, checkpoint=None,
                     request=None, used=[], closed=[], applied=[])
        try:
            with self.connect() as db:
                db.execute("INSERT INTO pretest_sim.runs "
                           "(scope_id,scope,plan,teacher_id,guide_id,expires_at,state) "
                           "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                           (scope.scope_id, Jsonb(data), Jsonb(frozen), teacher_id, guide_id,
                            expires_at, Jsonb(state)))
        except UniqueViolation:
            raise Rejected("该轮次已建立") from None
        return state["task"]["task_id"]

    @contextmanager
    def locked(self, access: Access, *roles, paused=False, history=False):
        require(access.role in roles, "此角色无权操作")
        with self.connect() as db:
            require(not db.autocommit, "需要事务连接")
            row = db.execute("SELECT * FROM pretest_sim.runs WHERE scope_id=%s FOR UPDATE",
                             (access.scope.scope_id,)).fetchone()
            require(row and row["scope"] == access.scope.model_dump(), "授权范围无效")
            actor = {"teacher": row["teacher_id"], "guide": row["guide_id"],
                     "student": row["scope"]["learner_ref"]}[access.role]
            require(actor == access.actor and row["expires_at"] > datetime.now(timezone.utc),
                    "授权无效或已到期")
            status = row["state"]["status"]
            require(status == "active" or (paused and status == "paused")
                    or (history and status == "skipped"), "当前进度已暂停或结束")
            run = Run(db, access, row)
            original = fingerprint(run.state)
            yield run
            if fingerprint(run.state) != original:
                db.execute("UPDATE pretest_sim.runs SET state=%s WHERE scope_id=%s",
                           (Jsonb(run.state), run.scope_id))
