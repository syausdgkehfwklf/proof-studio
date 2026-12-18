"""Immutable edits and reproducible incremental indexing of complete courses."""

from dataclasses import asdict, replace

from fastapi import HTTPException

from .. import course_store as kb
from .. import db, notation
from . import ingest, proofs
from .organize import organize


def edition_row(version):
    row = db.one(
        "SELECT * FROM kb_versions WHERE id=%s AND origin ? 'import_id'", (version,)
    )
    if not row:
        raise HTTPException(404, "找不到整章版本")
    return row


def from_data(data):
    return kb.Entry(
        **{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()}
    )


def restore(v):
    pages = db.all_rows(
        "SELECT page AS number,label,raw,image FROM kb_pages WHERE version=%s ORDER BY page",
        (v["id"],),
    )
    with db.connect() as con:
        rows = kb.entries(con, v["id"])
    return kb.Edition(
        v["course"],
        v["material"],
        v["title"],
        v["digest"],
        v["origin"],
        tuple(kb.Page(**p) for p in pages),
        tuple(from_data(r["data"]) for r in rows.values()),
    )


def changed(book, change):
    origin = dict(book.origin)
    items = {i.code: i for i in book.entries}
    key = change["code"]
    if key not in items:
        raise ValueError("请先选择有效条目")
    x = items[key]
    action = change["action"]
    if action == "edit":
        title, body = change["title"].strip(), change["body"].strip()
        if not title or not body:
            raise ValueError("标题和内容均不能为空")
        formulas = tuple(
            dict.fromkeys(
                [s.strip() for s in change["formulas"] if s.strip()]
                + list(notation.relations(body))
            )
        )
        items[key] = replace(
            x, title=title, body=body, formulas=formulas, basis=tuple(change["basis"])
        )
    elif action == "merge":
        other = change["other"]
        if other not in items or other == key or items[other].kind != x.kind:
            raise ValueError("请选择两个同类条目进行合并")
        y = items.pop(other)
        basis = tuple(
            dict.fromkeys(k for k in x.basis + y.basis if k not in (key, other))
        )
        items[key] = replace(
            x,
            title=change["title"].strip() or x.title,
            body=x.body + "\n" + y.body,
            refs=x.refs + y.refs,
            basis=basis,
            aliases=x.aliases + y.aliases,
            formulas=x.formulas + y.formulas,
        )
        for code, item in items.items():
            if other in item.basis:
                items[code] = replace(
                    item,
                    basis=tuple(
                        dict.fromkeys(key if k == other else k for k in item.basis)
                    ),
                    topic=x.topic if item.topic == y.topic else item.topic,
                )
        origin["merged"] = {
            **origin.get("merged", {}),
            key: [*origin.get("merged", {}).get(key, []), other],
        }
    elif action == "split":
        # Teachers mark a cut on the original lines and another in the normalized text.
        cut, at = change["cut"], change["offset"]
        new = change["second_title"].strip()
        if (
            not new
            or not 0 < cut < len(x.body)
            or not (x.body[:cut].strip() and x.body[cut:].strip())
        ):
            raise ValueError("请在正文中间指定拆分位置，填写第二个标题")
        refs = [[], []]
        for r in x.refs:
            p = book.pages[r["page"] - 1]
            if p.number != change["page"]:
                refs[int(p.number > change["page"])].append(r)
            else:
                for j, (a, b) in enumerate(
                    ((r["start"], min(at, r["end"])), (max(at, r["start"]), r["end"]))
                ):
                    if a < b and p.raw[a:b].strip():
                        refs[j].append(p.fragment(r["locator"], a, b))
        if not all(refs):
            raise ValueError("请在原文中间标出对应的拆分位置")
        number = 2
        while key + "-" + str(number) in items:
            number += 1
        new_key = key + "-" + str(number)
        if len(new_key) > 64:
            raise ValueError("拆分层级过多")
        left = replace(
            x,
            body=x.body[:cut].strip(),
            refs=tuple(refs[0]),
            formulas=notation.relations(x.body[:cut]),
        )
        right = replace(
            x,
            body=x.body[cut:].strip(),
            refs=tuple(refs[1]),
            formulas=notation.relations(x.body[cut:]),
            code=new_key,
            topic=x.topic if x.kind == "证明" else new_key,
            title=new,
        )
        result = {}
        for code, item in items.items():
            if code == key:
                result[key] = left
                result[new_key] = right
            else:
                result[code] = (
                    replace(item, basis=item.basis + (new_key,))
                    if key in item.basis
                    else item
                )
        items = result
    else:
        raise ValueError("未知修订方式")
    return replace(book, origin=origin, entries=tuple(items.values()))


def save_edit(version, change):
    v = edition_row(version)
    if v["state"] not in {"draft", "live"}:
        raise HTTPException(409, "历史版本只可查阅")
    book = restore(v)
    revised = changed(book, change)
    affected = {change["code"]}
    if change["action"] == "merge":
        affected.add(change["other"])
    signature = {
        x.code: kb.fingerprint(asdict(x)) for x in book.entries if x.code in affected
    }
    revised.origin["edits"] = [
        *book.origin.get("edits", []),
        {"before": signature, "change": change},
    ]
    saved = kb.import_edition(revised, parent=version)
    proofs.run_tasks(saved["version"])
    return saved


def carry_edits(book, previous):
    for edit in previous.get("edits", []):
        before = edit["before"]
        current = {
            x.code: kb.fingerprint(asdict(x)) for x in book.entries if x.code in before
        }
        try:
            if before != current:
                raise ValueError("原页已变化")
            candidate = changed(book, edit["change"])
            kb.validate(candidate)
            book = candidate
            book.origin.setdefault("edits", []).append(edit)
        except (KeyError, IndexError, ValueError):
            affected = {
                r["page"] for x in book.entries if x.code in before for r in x.refs
            }
            for p in book.origin["pages"]:
                if not affected or p["page"] in affected:
                    p["issues"].append(
                        "旧版教师修订与新版冲突，请核对历史版本 · " + "、".join(before)
                    )
    return book


def generate(source):
    with db.connect() as guard:
        if not ingest.try_lock(guard, source):
            raise HTTPException(409, "课件仍在处理中")
        s = ingest.source_info(source)
        pages = ingest.read_pages(source, True)
        hashes = [kb.fingerprint([p["hash"], p["detail"]]) for p in pages]
        v = edition_row(s["latest_version"]) if s["latest_version"] else None
        if (
            v
            and hashes == v["origin"]["page_hashes"]
            and (v["origin"].get("pipeline") == 2 or v["state"] != "draft")
        ):
            saved = {"version": v["id"], "revision": v["revision"], "created": False}
        else:
            prior = db.one(
                "SELECT id,origin FROM kb_versions WHERE course=%s AND material=%s ORDER BY revision DESC LIMIT 1",
                (s["course"], s["material"]),
            )
            book = organize(s, pages)
            if prior:
                book = carry_edits(book, prior["origin"])
            saved = kb.import_edition(book, parent=prior["id"] if prior else 0)
        if not v or saved["created"] or v["state"] == "draft":
            proofs.run_tasks(saved["version"])
        return saved
