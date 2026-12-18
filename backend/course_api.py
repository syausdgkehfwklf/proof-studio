"""Workbench operations only. This router is mounted inside the administrator guard."""

from base64 import b64encode
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from . import db
from .collaboration import ID, Strict, Text
from .course_search import Scope, retrieve
from .course_store import disputed, entries, review

router = APIRouter(prefix="/course-library")


@router.get("")
def catalog():
    return db.all_rows("""SELECT v.id,v.course,v.material,v.revision,v.title,v.digest,v.state,
        v.origin,c.title AS course_title,min(p.page) AS first,max(p.page) AS last,count(*) AS pages
        FROM kb_versions v JOIN courses c ON v.course=c.id JOIN kb_pages p ON p.version=v.id
        GROUP BY v.id,c.title ORDER BY v.id DESC""")


def edition(version):
    row = db.one("SELECT * FROM kb_versions WHERE id=%s", (version,))
    if not row:
        raise HTTPException(404, "资料版本不存在")
    return row


@router.get("/{version}")
def outline(version: int):
    v = edition(version)
    with db.connect() as con:
        rows = entries(con, version)
        blocked = disputed(con, version, rows)
        events = con.execute(
            """SELECT action,created,actor,detail->>'note' AS note,
            detail->'codes' AS codes FROM kb_events WHERE version=%s ORDER BY id DESC""",
            (version,),
        ).fetchall()
        derivative = None
        if v["origin"].get("derivative"):
            old = con.execute(
                """SELECT s.title,s.revision,string_agg(c.body,E'\n' ORDER BY c.part) AS body
                FROM sources s JOIN chunks c ON c.source=s.id WHERE s.title=%s GROUP BY s.id""",
                (v["origin"]["derivative"],),
            ).fetchone()
            if old and db.fingerprint(old.pop("body")) == v["origin"]["derived_hash"]:
                derivative = old
        return {
            "events": events,
            "derivative": derivative,
            "entries": [
                {
                    "code": k,
                    "topic": r["topic"],
                    "kind": r["data"]["kind"],
                    "title": r["data"]["title"],
                    "page": r["data"]["refs"][0]["page"],
                    "verification": r["verification"],
                    "disputed": k in blocked,
                    "hints": len(r["data"]["hints"]),
                    "hints_allowed": r["hints_allowed"],
                }
                for k, r in rows.items()
            ],
        }


@router.get("/{version}/page/{page}")
def preview(version: int, page: int):
    row = db.one(
        "SELECT label,raw,image FROM kb_pages WHERE version=%s AND page=%s",
        (version, page),
    )
    if not row:
        raise HTTPException(404, "页码不在当前版本中")
    image = row.pop("image")
    return dict(**row, image=b64encode(image).decode("ascii") if image else None)


class AuditQuery(Strict):
    query: str = Field(default="", max_length=500)
    topic: str = Field(default="", max_length=120)
    node: str = Field(default="", max_length=64)
    original: bool = False


@router.post("/{version}/search")
def inspect(version: int, q: AuditQuery):
    v = edition(version)
    if not q.query and not q.node:
        raise HTTPException(422, "请输入问题或选择条目")
    scope = Scope(
        v["course"], v["material"], "review", "review", q.topic, version, q.node
    )
    return retrieve(scope, q.query, original=q.original)


class Decision(Strict):
    action: Literal["verify", "publish", "withdraw", "flag", "resolve"]
    codes: list[ID] = Field(default_factory=list, max_length=2000)
    note: Text
    allow_hints: bool = False
    confirm_proof: bool = False
    issue: int | None = Field(default=None, ge=1)
    confirmed: Literal[True]


@router.post("/{version}/review")
def decide(version: int, change: Decision):
    return review(version, **change.model_dump(exclude={"confirmed"}))
