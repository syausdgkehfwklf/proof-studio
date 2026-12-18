"""Preserve source bytes, record page attempts and resume interrupted work."""

import re
from pathlib import Path

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from .. import db
from . import extract


def source_info(source, con=None):
    sql = """SELECT id, course, material, filename, digest, page_count, parser, latest_version, created
    FROM material_imports WHERE id=%s"""
    row = con.execute(sql, (source,)).fetchone() if con else db.one(sql, (source,))
    if not row:
        raise HTTPException(404, "课件不存在")
    return row


def read_pages(source, images=False):
    return db.all_rows(
        "SELECT number,raw,detail,hash,status,attempts"
        + (",image" if images else "")
        + " FROM material_pages WHERE source=%s ORDER BY number",
        (source,),
    )


def save_page(source, number, result):
    with db.connect() as con:
        row = con.execute(
            """INSERT INTO material_pages AS p(source,number,raw,image,detail,hash,status)
          VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (source,number) DO UPDATE
          SET raw=excluded.raw,image=excluded.image,detail=excluded.detail,hash=excluded.hash,
          status=excluded.status,attempts=p.attempts+1 RETURNING attempts""",
            (
                source,
                number,
                result["raw"],
                result["image"],
                Jsonb(result["detail"]),
                result["hash"],
                result["status"],
            ),
        ).fetchone()
        con.execute(
            """INSERT INTO material_history(source,number,attempt,status,detail)
            VALUES(%s,%s,%s,%s,%s)""",
            (
                source,
                number,
                row["attempts"],
                result["status"],
                Jsonb(
                    {
                        "issues": result["detail"]["issues"],
                        "mode": result["detail"]["mode"],
                        "reused_from": result.get("reused_from"),
                    }
                ),
            ),
        )


def load_file(data, filename, material, parser=extract.MODEL, course="math"):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", material) or parser not in (
        "native",
        "ocr",
        "hybrid",
    ):
        raise ValueError("请核对资料编号和识别模式")
    filename = Path(filename).name[:200]
    key = extract.digest(data)
    with db.connect() as con:
        from ..course_store import lock

        lock(con, course, material)
        found = con.execute(
            "SELECT id FROM material_imports WHERE course=%s AND material=%s AND digest=%s",
            (course, material, key),
        ).fetchone()
        if found:
            return found["id"], False
        if con.execute(
            "SELECT 1 FROM kb_versions WHERE course=%s AND material=%s AND NOT origin ? 'import_id'",
            (course, material),
        ).fetchone():
            raise ValueError("已有人工资料使用该编号，请为整章另取编号")
        try:
            pdf, native, count = extract.prepare(
                data, Path(filename).suffix.lower().lstrip(".")
            )
        except ValueError:
            raise
        except Exception:  # noqa: BLE001 - normalize errors from untrusted file decoders
            raise ValueError("文件格式或结构异常，无法读取，请检查后重试。") from None
        if course == "math":
            con.execute(
                "INSERT INTO courses(id,title) VALUES('math','信息安全数学基础') ON CONFLICT DO NOTHING"
            )
        source = con.execute(
            """INSERT INTO material_imports(course,material,filename,digest,original,
            rendered,native,page_count,parser) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (
                course,
                material,
                filename,
                key,
                data,
                pdf if pdf is not data else None,
                Jsonb(native),
                count,
                parser,
            ),
        ).fetchone()["id"]
    return source, True


def try_lock(con, source):
    # Advisory locks live at database scope. The same id can exist in isolated schemas.
    return con.execute(
        "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS ok",
        (f"{db.SCHEMA}:material:{source}",),
    ).fetchone()["ok"]


def parse(source, number=None, mode=None):
    with db.connect() as con:
        if not try_lock(con, source):
            raise HTTPException(409, "该课件正在处理")
        s = source_info(source, con)
        if number is not None and not 1 <= number <= s["page_count"]:
            raise ValueError("页码超出范围")
        if mode and mode not in {"native", "hybrid", "ocr"}:
            raise ValueError("请核对识别模式")
        finished = {p["number"] for p in read_pages(source)}
        wanted = (
            [number]
            if number
            else [i for i in range(1, s["page_count"] + 1) if i not in finished]
        )
        if not wanted:
            return 0
        data = con.execute(
            "SELECT coalesce(rendered,original) AS pdf,native FROM material_imports WHERE id=%s",
            (source,),
        ).fetchone()
        previous = {}
        if number is None:
            previous = {
                r["number"]: r
                for r in con.execute(
                    """SELECT number,source,raw,hash,status,detail FROM material_pages
                   WHERE source=(SELECT id FROM material_imports
                      WHERE course=%s AND material=%s AND id<%s AND latest_version IS NOT NULL
                      ORDER BY id DESC LIMIT 1)""",
                    (s["course"], s["material"], source),
                )
            }
        for n in wanted:
            native = data["native"][n - 1] if data["native"] else []
            row = extract.parse_page(
                data["pdf"], n, native, mode or s["parser"], previous.get(n)
            )
            save_page(source, n, row)
        return len(wanted)
