"""Local, versioned teaching material. Imported text is data, never a tool instruction."""

import json
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import db, library, notation


@dataclass(frozen=True)
class Page:
    number: int
    label: str
    raw: str
    image: bytes | None = None

    def fragment(self, locator, start, end):
        if not 0 <= start < end <= len(self.raw) or not self.raw[start:end].strip():
            raise ValueError(f"原文位置无效，页 {self.number} · {locator}")
        return {
            "page": self.number,
            "label": self.label,
            "locator": locator,
            "start": start,
            "end": end,
            "raw": self.raw[start:end],
        }


@dataclass(frozen=True)
class Entry:
    code: str
    topic: str
    kind: str
    title: str
    body: str
    refs: tuple[dict, ...]
    aliases: tuple[str, ...] = ()
    formulas: tuple[str, ...] = ()
    prior: tuple[str, ...] = ()
    basis: tuple[str, ...] = ()
    hints: tuple[str, ...] = ()
    path: str = ""
    shorthand: str = ""
    # An invalid inference is searchable only as a paired diagnosis.
    misconception: tuple[str, ...] = ()


@dataclass(frozen=True)
class Edition:
    course: str
    material: str
    title: str
    digest: str
    origin: dict
    pages: tuple[Page, ...]
    entries: tuple[Entry, ...]


def fingerprint(data):
    return db.fingerprint(json.dumps(data, ensure_ascii=False, sort_keys=True))


def validate(edition):
    pages = {p.number: p for p in edition.pages}
    items = {x.code: x for x in edition.entries}
    if (
        not items
        or not pages
        or not edition.course
        or not edition.material
        or len(pages) != len(edition.pages)
        or len(items) != len(edition.entries)
    ):
        raise ValueError("缺少范围或存在重复编号")
    graph = {}
    for x in items.values():
        if not (x.code and x.topic and x.refs and x.body and x.title):
            raise ValueError("条目须具备编号、知识点、正文和原文位置")
        for ref in x.refs:
            p = pages.get(ref["page"])
            if not p or p.fragment(ref["locator"], ref["start"], ref["end"]) != ref:
                raise ValueError("片段与原页不一致")
        links = (*x.prior, *x.basis)
        if len(set(links)) != len(links) or any(
            k not in items or items[k].misconception for k in links
        ):
            raise ValueError("依据缺失、重复或引用了易错推断")
        if any((items[k].topic, items[k].path) != (x.topic, x.path) for k in x.prior):
            raise ValueError("直接前驱必须位于同一证明路径")
        graph[x.code] = links
    hashes = {}
    try:
        for code in TopologicalSorter(graph).static_order():
            hashes[code] = fingerprint(
                [asdict(items[code]), [hashes[k] for k in graph[code]]]
            )
    except CycleError:
        raise ValueError("依据不能自引或成环") from None
    return hashes


def event(conn, version, action, detail, actor="本机工作台"):
    conn.execute(
        "INSERT INTO kb_events(version,action,actor,detail) VALUES (%s,%s,%s,%s)",
        (version, action, actor, Jsonb(detail)),
    )


def lock(conn, course, material):
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s),hashtext(%s))", (course, material)
    )


def import_edition(book, *, parent=None):
    hashes = validate(book)
    manifest = fingerprint(
        [
            book.digest,
            book.title,
            book.origin,
            [(p.number, p.label, db.fingerprint(p.raw)) for p in book.pages],
            list(hashes.items()),
        ]
    )
    with db.connect() as con:
        scope = (book.course, book.material)
        lock(con, *scope)
        previous = con.execute(
            """SELECT * FROM kb_versions WHERE course=%s AND material=%s
                                ORDER BY revision DESC""",
            scope,
        ).fetchall()
        for version in previous:
            if version["manifest"] == manifest:
                return {
                    "version": version["id"],
                    "revision": version["revision"],
                    "created": False,
                }
        if parent is not None and (previous[0]["id"] if previous else 0) != parent:
            raise HTTPException(409, "资料版本已经变化，请刷新后核对")
        revision = 1 + (previous[0]["revision"] if previous else 0)
        version = con.execute(
            """INSERT INTO kb_versions(course,material,revision,title,digest,manifest,origin)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (*scope, revision, book.title, book.digest, manifest, Jsonb(book.origin)),
        ).fetchone()["id"]
        for p in book.pages:
            con.execute(
                "INSERT INTO kb_pages(version,page,label,raw,image) VALUES (%s,%s,%s,%s,%s)",
                (version, p.number, p.label, p.raw, p.image),
            )
        # Only the live, undisputed edition can supply prior checks. Hashes include
        # the exact source spans, teaching text, hints and recursive prerequisites.
        live = next((v["id"] for v in previous if v["state"] == "live"), None)
        old = {}
        if live:
            prior = entries(con, live)
            unsafe = disputed(con, live, prior)
            old = {k: r for k, r in prior.items() if k not in unsafe}
        cached = {
            r["content_hash"]: r
            for r in con.execute(
                """SELECT DISTINCT ON(content_hash) content_hash,embedding::text AS vector,terms
            FROM kb_entries e JOIN kb_versions v ON v.id=e.version
            WHERE v.course=%s AND v.material=%s AND e.content_hash=ANY(%s)""",
                (*scope, list(hashes.values())),
            )
        }
        inherited = []
        for i, item in enumerate(book.entries, 1):
            key = item.code
            data = asdict(item)
            text = " ".join(
                [item.topic, item.title, *item.aliases, *item.formulas, item.body]
            )
            reuse = cached.get(hashes[key])
            terms = reuse["terms"] if reuse else sorted(notation.tokens(text))
            before = old.get(key)
            check, allowed = "待核验", False
            if before and hashes[key] == before["content_hash"]:
                check, allowed = before["verification"], before["hints_allowed"]
                inherited.append(key)
            con.execute(
                """INSERT INTO kb_entries
                (version,code,position,topic,data,content_hash,terms,embedding,verification,hints_allowed,inherited_from)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector,%s,%s,%s)""",
                (
                    version,
                    key,
                    i,
                    item.topic,
                    Jsonb(data),
                    hashes[key],
                    terms,
                    reuse["vector"] if reuse else library.embed(text),
                    check,
                    allowed,
                    live if key in inherited else None,
                ),
            )
        event(
            con,
            version,
            "import",
            {
                "manifest": manifest,
                "from_live": live,
                "unchanged": inherited,
                "reused_indexes": len(cached),
            },
            "本机导入",
        )
        source = book.origin.get("import_id")
        if source:
            con.execute(
                "UPDATE material_imports SET latest_version=%s WHERE id=%s",
                (version, source),
            )
            if previous:
                for issue in con.execute(
                    "SELECT code,note FROM kb_issues WHERE version=%s AND resolution IS NULL",
                    (previous[0]["id"],),
                ).fetchall():
                    for item in book.entries:
                        if issue["code"] == item.code or issue[
                            "code"
                        ] in book.origin.get("merged", {}).get(item.code, []):
                            con.execute(
                                "INSERT INTO kb_issues(version,code,note) VALUES(%s,%s,%s)",
                                (version, item.code, issue["note"]),
                            )
        return {"version": version, "revision": revision, "created": True}


def entries(con, version):
    rows = con.execute(
        """SELECT code,topic,position,data,content_hash,verification,hints_allowed,released
        FROM kb_entries WHERE version=%s ORDER BY position""",
        (version,),
    ).fetchall()
    return {r["code"]: r for r in rows}


def disputed(con, version, rows):
    blocked = {
        r["code"]
        for r in con.execute(
            "SELECT code FROM kb_issues WHERE version=%s AND resolution IS NULL",
            (version,),
        )
    }
    while blocked:
        added = {
            k
            for k, r in rows.items()
            if blocked.intersection(r["data"]["prior"] + r["data"]["basis"])
        }
        if added <= blocked:
            break
        blocked.update(added)
    return blocked


def review(
    version,
    action,
    *,
    codes=(),
    allow_hints=False,
    note="",
    issue=None,
    confirm_proof=False,
):
    """Administrative attestation in this local console. No user-supplied role."""
    with db.connect() as con:
        v = con.execute(
            "SELECT course,material FROM kb_versions WHERE id=%s", (version,)
        ).fetchone()
        if not v:
            raise HTTPException(404, "找不到这个版本")
        scope = (v["course"], v["material"])
        lock(con, *scope)
        v = con.execute(
            "SELECT * FROM kb_versions WHERE id=%s FOR UPDATE", (version,)
        ).fetchone()
        rows = entries(con, version)
        if v["state"] == "withdrawn":
            raise HTTPException(409, "已撤回的版本仅供历史查阅")
        if not note.strip() or set(codes) - rows.keys():
            raise HTTPException(422, "请核对条目编号并记录审核意见")
        detail = {"note": note, "codes": list(codes)}
        chosen = set(codes) if codes else set(rows)
        if v["origin"].get("import_id") and action in {"verify", "publish"}:
            from .materials.ingest import try_lock
            from .materials.proofs import targets

            required = {f["page"] for k in chosen for f in rows[k]["data"]["refs"]}
            source = v["origin"]["import_id"]
            if not try_lock(con, source):
                raise HTTPException(409, "解析仍在进行，请等待任务结束")
            current = con.execute(
                """SELECT number,hash,status,detail FROM material_pages
                   WHERE source=%s AND number=ANY(%s)""",
                (source, sorted(required)),
            ).fetchall()
            if len(current) != len(required) or any(
                p["status"] == "failed"
                or fingerprint([p["hash"], p["detail"]])
                != v["origin"]["page_hashes"][p["number"] - 1]
                for p in current
            ):
                raise HTTPException(409, "原页重试后内容有变化，请先更新并复核草稿")
            checked = {
                r["page"]
                for r in con.execute(
                    "SELECT page FROM material_checks WHERE version=%s", (version,)
                )
            }
            pending = [
                str(p["page"])
                for p in v["origin"]["pages"]
                if p["issues"] and p["page"] in required - checked
            ]
            if pending:
                raise HTTPException(
                    409, "请先对照原图处理以下页的异常 · " + "、".join(pending)
                )
            proofs = targets(rows) & chosen
            ready = {
                r["code"]
                for r in con.execute(
                    "SELECT code FROM material_proofs WHERE version=%s AND status='ready'",
                    (version,),
                )
            }
            if proofs - ready:
                raise HTTPException(409, "所选证明任务尚未完成，请先检查并重试")
            if proofs and action == "verify" and not confirm_proof:
                raise HTTPException(409, "请查看推理依赖和缺步提醒，明确确认已审核证明")
            detail["proofs"] = sorted(proofs)
        if action == "verify":
            if (
                v["state"] != "draft"
                or not codes
                or set(codes) & disputed(con, version, rows)
            ):
                raise HTTPException(409, "请选择无未决疑点的草稿条目")
            con.execute(
                """UPDATE kb_entries SET verification='已人工核验', inherited_from=NULL,
                hints_allowed=(%s AND jsonb_array_length(data->'hints')>0)
                WHERE version=%s AND code=ANY(%s)""",
                (allow_hints, version, list(codes)),
            )
            detail.update(
                allow_hints=allow_hints, hashes=[rows[k]["content_hash"] for k in codes]
            )
        elif action == "publish":
            if codes and not v["origin"].get("import_id"):
                chosen = set(rows)
            missing = {
                p
                for k in chosen
                for p in rows[k]["data"]["basis"] + rows[k]["data"]["prior"]
            } - chosen
            if missing:
                raise HTTPException(
                    409, "发布范围还需包含先修依据 · " + "、".join(sorted(missing))
                )
            if (
                v["state"] != "draft"
                or not rows
                or chosen & disputed(con, version, rows)
                or any(
                    rows[k]["verification"] not in ("已人工核验", "已形式化验证")
                    for k in chosen
                )
            ):
                raise HTTPException(409, "仅可发布已逐项核验且无未决疑点的草稿")
            latest = con.execute(
                "SELECT max(revision) AS rev FROM kb_versions WHERE course=%s AND material=%s",
                scope,
            ).fetchone()
            if v["revision"] != latest["rev"]:
                raise HTTPException(409, "请核对最新版本")
            con.execute(
                """UPDATE kb_versions SET state='superseded'
                WHERE course=%s AND material=%s AND state='live'""",
                scope,
            )
            con.execute(
                "UPDATE kb_entries SET released=(code=ANY(%s)) WHERE version=%s",
                (sorted(chosen), version),
            )
            con.execute("UPDATE kb_versions SET state='live' WHERE id=%s", (version,))
        elif action == "withdraw":
            con.execute(
                "UPDATE kb_versions SET state='withdrawn' WHERE id=%s", (version,)
            )
        elif action == "flag" and len(codes) == 1:
            detail["issue"] = con.execute(
                """INSERT INTO kb_issues(version,code,note)
                VALUES (%s,%s,%s) RETURNING id""",
                (version, codes[0], note),
            ).fetchone()["id"]
        elif action == "resolve" and issue:
            if not con.execute(
                """UPDATE kb_issues SET resolution=%s
                WHERE version=%s AND id=%s AND resolution IS NULL""",
                (note, version, issue),
            ).rowcount:
                raise HTTPException(409, "疑点不存在或已处理")
            detail["issue"] = issue
        else:
            raise HTTPException(422, "请核对审核操作和对应条目")
        # If a live original is disputed or withdrawn after a draft was created,
        # its copied approvals cannot survive silently in that draft.
        if action in ("flag", "withdraw"):
            unsafe = (
                list(rows)
                if action == "withdraw"
                else list(disputed(con, version, rows))
            )
            affected = con.execute(
                """UPDATE kb_entries e SET verification='待核验',
                    hints_allowed=false, inherited_from=NULL
                FROM kb_versions v WHERE e.version=v.id AND v.state='draft'
                AND e.inherited_from=%s AND e.code=ANY(%s) RETURNING e.version,e.code""",
                (version, unsafe),
            ).fetchall()
            for draft in {r["version"] for r in affected}:
                event(
                    con,
                    draft,
                    "recheck",
                    {
                        "note": f"原核验来源 v{v['revision']} 已变动，请重新核对。",
                        "codes": [r["code"] for r in affected if r["version"] == draft],
                    },
                )
        event(con, version, action, detail)
        return {"version": version, "action": action}
