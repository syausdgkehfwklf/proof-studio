"""Administrative UI. The classroom retrieval service has no raw import endpoints."""

from base64 import b64encode
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, UploadFile
from pydantic import Field

from .. import course_store as kb
from .. import db
from ..collaboration import ID, Strict
from . import build, extract, ingest, proofs

router = APIRouter(prefix="/materials")
Mode = Literal["hybrid", "native", "ocr"]


def checked(func, *args):
    try:
        return func(*args)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("")
def list_sources():
    return db.all_rows("""SELECT i.id,i.material,i.filename,i.page_count,i.parser,i.latest_version,v.revision,
        v.state,i.created,(SELECT count(*) FROM material_pages p WHERE p.source=i.id) AS done
        FROM material_imports i LEFT JOIN kb_versions v ON i.latest_version=v.id ORDER BY i.id DESC""")


@router.post("")
def upload(
    file: UploadFile,
    material: Annotated[str, Form()],
    parser: Annotated[Mode, Form()] = "hybrid",
):
    data = file.file.read(extract.MAX_BYTES + 1)
    source, created = checked(
        ingest.load_file, data, file.filename or "", material, parser
    )
    return {"id": source, "created": created}


@router.post("/{source}/parse")
def parse(source: int):
    return {"parsed": checked(ingest.parse, source)}


@router.post("/{source}/pages/{number}/retry")
def retry_page(source: int, number: int, mode: Mode = "hybrid"):
    return {"parsed": checked(ingest.parse, source, number, mode)}


@router.post("/{source}/generate")
def generate(source: int):
    return checked(build.generate, source)


@router.get("/{source}")
def detail(source: int):
    info = ingest.source_info(source)
    pages = ingest.read_pages(source)
    v = build.edition_row(info["latest_version"]) if info["latest_version"] else None
    metadata = {p["page"]: p for p in v["origin"]["pages"]} if v else {}
    checked_pages = {}
    entries = []
    tasks = []
    if v:
        checked_pages = {
            p["page"]: p["note"]
            for p in db.all_rows(
                "SELECT * FROM material_checks WHERE version=%s", (v["id"],)
            )
        }
        with db.connect() as con:
            rows = kb.entries(con, v["id"])
            blocked = kb.disputed(con, v["id"], rows)
            entries = [
                dict(
                    **r["data"],
                    verification=r["verification"],
                    blocked=k in blocked,
                    released=v["state"] == "live" and r["released"],
                    hints_allowed=r["hints_allowed"],
                )
                for k, r in rows.items()
            ]
            tasks = con.execute(
                "SELECT code,status,graph,reason,reused_from,attempts,task FROM material_proofs WHERE version=%s",
                (v["id"],),
            ).fetchall()
    summary = []
    dirty = False
    for p in pages:
        n = p["number"]
        m = metadata.get(n, {})
        updated = bool(
            v
            and kb.fingerprint([p["hash"], p["detail"]])
            != v["origin"]["page_hashes"][n - 1]
        )
        dirty |= updated
        summary.append(
            {
                "number": n,
                "status": p["status"],
                "attempts": p["attempts"],
                "title": m.get("title", ""),
                "section": m.get("section", ""),
                "role": m.get("role", ""),
                "issues": p["detail"]["issues"]
                if updated
                else m.get("issues", p["detail"]["issues"]),
                "check": checked_pages.get(n) if not updated else None,
                "changed": updated,
            }
        )
    return dict(
        **info,
        state=v["state"] if v else None,
        revision=v["revision"] if v else None,
        dirty=dirty,
        pages=summary,
        entries=entries,
        tasks=tasks,
    )


@router.get("/{source}/pages/{number}")
def get_page(source: int, number: int):
    page = db.one(
        "SELECT raw,detail,image FROM material_pages WHERE source=%s AND number=%s",
        (source, number),
    )
    if not page:
        raise HTTPException(404, "尚无该页记录")
    page["image"] = b64encode(page["image"]).decode("ascii") if page["image"] else None
    page["history"] = db.all_rows(
        "SELECT attempt,status,detail FROM material_history WHERE source=%s AND number=%s ORDER BY attempt DESC",
        (source, number),
    )
    return page


@router.post("/versions/{version}/tasks/{code}")
def retry(version: int, code: str):
    return checked(proofs.run_tasks, version, code)


class Change(Strict):
    action: Literal["edit", "merge", "split"]
    code: ID
    title: str = Field("", max_length=180)
    body: str = Field("", max_length=24000)
    basis: list[ID] = Field(default_factory=list, max_length=100)
    formulas: list[str] = Field(default_factory=list, max_length=500)
    other: str = ""
    second_title: str = Field("", max_length=180)
    cut: int = 0
    page: int = 0
    offset: int = 0


@router.post("/versions/{version}/edit")
def edit(version: int, change: Change):
    return checked(build.save_edit, version, change.model_dump())


class Check(Strict):
    note: str = Field(min_length=1, max_length=500)
    confirmed: Literal[True]


@router.post("/versions/{version}/pages/{number}/confirm")
def confirm(version: int, number: int, change: Check):
    v = build.edition_row(version)
    if not change.note.strip() or not 1 <= number <= len(v["origin"]["pages"]):
        raise HTTPException(422, "请填写处理说明并核对页码")
    with db.connect() as con:
        kb.lock(con, v["course"], v["material"])
        s = ingest.source_info(v["origin"]["import_id"], con)
        p = con.execute(
            "SELECT status,hash,detail FROM material_pages WHERE source=%s AND number=%s",
            (s["id"], number),
        ).fetchone()
        if (
            s["latest_version"] != version
            or not p
            or p["status"] == "failed"
            or kb.fingerprint([p["hash"], p["detail"]])
            != v["origin"]["page_hashes"][number - 1]
            or con.execute(
                "SELECT state FROM kb_versions WHERE id=%s", (version,)
            ).fetchone()["state"]
            != "draft"
        ):
            raise HTTPException(409, "请先完成页面重试并更新草稿")
        con.execute(
            """INSERT INTO material_checks(version,page,note) VALUES(%s,%s,%s)
            ON CONFLICT(version,page) DO UPDATE SET note=excluded.note,created=now()""",
            (version, number, change.note),
        )
        kb.event(con, version, "page_review", {"page": number, "note": change.note})
    return {"page": number}
