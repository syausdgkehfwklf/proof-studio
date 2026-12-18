"""Acceptance of administrative import, scoped release and incremental updates."""

import pymupdf as fitz

from backend import db
from backend.course_search import Scope, retrieve
from backend.materials import build, extract, ingest, proofs
from evaluation.slide_sample import slides

ROOT = "/api/materials"


def pdf(pages):
    with fitz.open() as doc:
        for blocks in pages:
            p = doc.new_page()
            for i, s in enumerate(blocks):
                p.insert_text((40, 60 + i * 48), s, fontname="china-s", fontsize=18)
        return doc.tobytes()


def upload(client, data, key, ext="pdf"):
    r = client.post(ROOT, data={"material": key}, files={"file": ("材料." + ext, data)})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def draft(c, s):
    prefix = f"{ROOT}/{s}"
    assert c.post(prefix + "/parse").status_code == 200
    res = c.post(prefix + "/generate")
    assert res.status_code == 200, res.text
    return c.get(prefix).json()


def decision(c, v, action, codes, **more):
    return c.post(
        f"/api/course-library/{v}/review",
        json=dict(
            action=action, codes=codes, confirmed=True, note="隔离环境测试", **more
        ),
    )


def test_native_powerpoint(client):
    data = slides()
    for ext in ("pptx", "ppt"):
        if ext == "ppt":
            data = extract.convert(data, "pptx", "ppt")
            assert data[:4] == bytes.fromhex("d0cf11e0")
        s = upload(client, data, "format-" + ext, ext)
        result = draft(client, s)
        assert len(result["pages"]) == 2
        page = client.get(f"{ROOT}/{s}/pages/1").json()
        objects = page["detail"]["objects"]
        assert {"插图", "表格"} <= {o["kind"] for o in objects}, objects
        assert any(o.get("cells", [None])[-1] == ["3", "6"] for o in objects)
        assert "偶数" in page["raw"] and page["image"]
        assert any(
            b["formula"] and len(b["box"]) == 4 for b in page["detail"]["blocks"]
        )
        assert (
            db.one("SELECT original FROM material_imports WHERE id=%s", (s,))[
                "original"
            ]
            == data
        )


def test_retry_boundary_and_partial_release(client, monkeypatch):
    data = pdf(
        [
            ["奇偶性", "定义", "非负偶数。", "例", "二是偶数。"],
            ["奇偶性", "定理", "两个偶数之和是偶数。", "证明.", "设两个偶数。"],
        ]
    )
    s = upload(client, data, "recovery")
    base = f"{ROOT}/{s}"
    assert upload(client, data, "recovery") == s
    real = extract.page_record

    def broken(page, *args):
        if page.number == 1:
            raise RuntimeError("test only")
        return real(page, *args)

    with monkeypatch.context() as m:
        m.setattr(extract, "page_record", broken)
        client.post(base + "/parse")
    assert [p["status"] for p in client.get(base).json()["pages"]] == ["ok", "failed"]
    assert client.post(base + "/generate").status_code == 422
    assert client.post(base + "/pages/2/retry").status_code == 200
    assert client.post(base + "/pages/0/retry").status_code == 422
    with monkeypatch.context() as m:
        m.setattr(proofs, "dispatch", lambda *_: 1 / 0)
        result = draft(client, s)
    assert [p["attempts"] for p in result["pages"]] == [1, 2]
    assert [t["status"] for t in result["tasks"]] == ["failed"]
    v = result["latest_version"]
    node = result["tasks"][0]["code"]
    assert decision(client, v, "verify", [node], confirm_proof=True).status_code == 409
    assert client.post(f"{ROOT}/versions/{v}/tasks/{node}").status_code == 200
    result = client.get(base).json()
    assert result["tasks"][0]["status"] == "ready"
    assert result["tasks"][0]["attempts"] == 2
    assert not client.post(base + "/generate").json()["created"]
    assert decision(client, v, "verify", [node]).status_code == 409
    assert decision(client, v, "publish", [node]).status_code == 409
    chosen = [e["code"] for e in result["entries"] if e["kind"] != "例题"]
    item = next(e for e in result["entries"] if e["code"] == node)
    hidden = next(e for e in result["entries"] if e["kind"] == "例题")

    def search(aud, stage, key=item, level=1):
        return retrieve(
            Scope("math", "recovery", aud, stage, key["topic"], v, key["code"], level)
        )

    assert search("proof", "prepare")["status"] == "closed"
    assert search("guide", "guided")["status"] == "closed"
    all_keys = [x["code"] for x in result["entries"]]
    assert (
        decision(
            client, v, "verify", all_keys, allow_hints=True, confirm_proof=True
        ).status_code
        == 200
    )
    assert decision(client, v, "publish", [node]).status_code == 409
    assert decision(client, v, "flag", [node]).status_code == 200
    assert decision(client, v, "publish", chosen).status_code == 409
    issue = db.one("SELECT id FROM kb_issues WHERE version=%s", (v,))["id"]
    assert decision(client, v, "resolve", [], issue=issue).status_code == 200
    assert decision(client, v, "publish", chosen).status_code == 200
    assert search("proof", "prepare")["status"] == "found"
    for i in range(1, 4):
        hit = search("guide", "guided", level=i)
        assert set(hit) == {"status", "hint", "source"} and hit["source"]["page"] == 2
    assert search("guide", "pretest")["status"] == "closed"
    assert search("proof", "prepare", hidden)["status"] == "closed"
    assert search("guide", "guided", hidden)["status"] == "closed"
    assert decision(client, v, "withdraw", []).status_code == 200
    assert search("proof", "prepare")["status"] == "closed"


def test_teacher_edits_and_incremental(client):
    pages = [
        ["整除", "定义", "这是第一条。", "这是第二条。"],
        ["同余", "定义", "这里阐述同余。"],
        ["同余", "定理", "同余关系具有自反性。", "证明.", "由定义可得。"],
    ]
    s = upload(client, pdf(pages), "increment")
    result = draft(client, s)
    v = result["latest_version"]
    first = result["entries"][0]
    raw = first["refs"][0]
    change = {
        "action": "split",
        "code": first["code"],
        "cut": first["body"].index("\n"),
        "second_title": "第二段",
        "page": 1,
        "offset": raw["start"] + raw["raw"].rindex("\n"),
    }

    def edit(v, payload):
        r = client.post(f"{ROOT}/versions/{v}/edit", json=payload)
        assert r.status_code == 200, r.text
        return r.json()["version"]

    second = edit(v, change)
    changed = client.get(f"{ROOT}/{s}").json()
    assert len(changed["entries"]) == len(result["entries"]) + 1
    merged = edit(
        second,
        {
            "action": "merge",
            "code": first["code"],
            "other": changed["entries"][1]["code"],
            "title": "合并",
        },
    )
    corrected = edit(
        merged,
        {
            "action": "edit",
            "code": first["code"],
            "title": "教师保留",
            "body": "修订公式 a = 2k",
            "basis": [],
            "formulas": ["a=2k"],
        },
    )
    assert draft(client, s)["latest_version"] == corrected
    assert build.restore(build.edition_row(v)).entries[0].body == first["body"]
    pages[1][-1] = "同余的定义发生变更。"
    s2 = upload(client, pdf(pages), "increment")
    revision = draft(client, s2)
    reuse = db.all_rows(
        "SELECT detail FROM material_history WHERE source=%s ORDER BY number", (s2,)
    )
    assert [r["detail"]["reused_from"] for r in reuse] == [s, None, s]
    assert revision["entries"][0]["title"] == "教师保留"
    saved = revision["latest_version"]
    assert (
        db.one(
            "SELECT detail FROM kb_events WHERE version=%s AND action='import'",
            (saved,),
        )["detail"]["reused_indexes"]
        >= 1
    )
    assert revision["tasks"][0]["reused_from"] is None
    assert (
        client.post(
            f"{ROOT}/versions/{saved}/edit",
            json={
                "action": "edit",
                "code": first["code"],
                "title": "循环",
                "body": "测试",
                "basis": [first["code"]],
            },
        ).status_code
        == 422
    )


def test_page_exception_and_privacy(client):
    s = upload(
        client, pdf([["练习", "作业密码为", "不可检索的测试字符"]]), "private-page"
    )
    data = draft(client, s)
    assert data["pages"][0]["issues"]
    assert "不可检索" not in str(data["entries"])
    v = data["latest_version"]
    codes = [e["code"] for e in data["entries"]]
    assert decision(client, v, "verify", codes).status_code == 409
    assert (
        client.post(
            f"{ROOT}/versions/{v}/pages/1/confirm",
            json={"confirmed": True, "note": "已隔离口令"},
        ).status_code
        == 200
    )
    assert decision(client, v, "verify", codes).status_code == 200
    assert client.post(f"{ROOT}/{s}/pages/1/retry?mode=native").status_code == 200
    assert decision(client, v, "publish", codes).status_code == 409
    assert client.get(ROOT, headers={"authorization": "Bearer bad"}).status_code in {
        401,
        403,
    }
    for suffix in ("pptx", "ppt", "pdf"):
        assert (
            client.post(
                ROOT,
                data={"material": "bad"},
                files={"file": ("test." + suffix, b"bad")},
            ).status_code
            == 422
        )


def test_no_live_posting_from_tests(client):
    assert db.SCHEMA.startswith("test_")
    assert not db.one("SELECT 1 FROM proof_attempts")


def test_independent_import_locks(client):
    with db.connect() as a, db.connect() as b:
        assert ingest.try_lock(a, 1)
        assert not ingest.try_lock(b, 1)
        assert ingest.try_lock(b, 2)
        assert b.execute(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS ok",
            ("other_schema:material:1",),
        ).fetchone()["ok"]


def test_layout_preserves_indices():
    from backend.materials.layout import normalize_layout

    assert normalize_layout("p^{a}¹\n₁") == "p₁^{a₁}"
    assert normalize_layout("p^{a}¹\n₂") == "p^{a}¹\n₂"
    assert normalize_layout("q\nβ_{j}\nj\n") == "q_{j}^{β_{j}}\n"
    assert normalize_layout("x=^{y-1}\n2\n") == "x= (y-1)/2 "
    assert normalize_layout("(1 -1\npᵢ\n)") == "(1 - 1/pᵢ)"
