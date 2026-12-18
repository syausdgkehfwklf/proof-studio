"""The real chapter is imported from bytes in an isolated schema before any pilot comparison."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from backend import collaboration, db
from backend.course_search import Scope, retrieve
from backend.materials import build, ingest
from backend.proof import store
from backend.proof.contracts import Binding

PDF = Path(
    os.environ.get("COURSE_CHAPTER_PDF", Path.home() / "Desktop/第一章 基础知识.pdf")
)


def submit(v, x, guide=False, level=1):
    audience, stage, purpose = (
        ("guide", "guided", "hint") if guide else ("proof", "prepare", "analyze")
    )
    a = store.Access("isolated-proof-exam", "math", audience, stage)
    b = Binding(
        v="proof/1",
        kind="binding",
        request_id=uuid4().hex,
        task_id=uuid4().hex,
        matter_id=uuid4().hex,
        course="math",
        material="chapter-scope",
        version=v,
        revision=1,
        topic=x.topic,
        node=x.code,
        level=level if guide else None,
        purpose=purpose,
        audience=audience,
        stage=stage,
        providers=[],
    )
    task = store.issue(b, a, call_limit=0)
    return json.loads(collaboration.run(task, proof_access=a)["result"])


@pytest.mark.skipif(not PDF.exists(), reason="本机未提供第一章验收原件")
def test_independent_import_and_lesson_scopes(client):
    assert db.SCHEMA.startswith("test_")
    s, new = ingest.load_file(PDF.read_bytes(), PDF.name, "chapter-scope")
    assert new and ingest.parse(s) == 79
    v = build.generate(s)["version"]
    assert not build.generate(s)["created"] and ingest.parse(s) == 0
    info = build.edition_row(v)
    book = build.restore(info)
    rows = {x.code: x for x in book.entries}
    assert len(book.pages) == 79 and all(p.image and p.raw for p in book.pages)
    refs = {r["page"] for x in rows.values() for r in x.refs}
    assert refs == {
        p["page"] for p in info["origin"]["pages"] if p["role"] == "教学内容"
    }
    for start in (11, 17, 68):
        x = next(
            x for x in rows.values() if x.kind == "证明" and x.refs[0]["page"] == start
        )
        assert [r["page"] for r in x.refs] == [start, start + 1]
        assert rows[x.basis[0]].kind == "定理"
    tasks = db.all_rows("SELECT * FROM material_proofs WHERE version=%s", (v,))
    assert tasks and all(p["status"] == "ready" for p in tasks)
    for task in tasks:
        for node in task["graph"]["nodes"]:
            assert (
                book.pages[node["page"] - 1].raw[node["start"] : node["end"]]
                == node["text"]
            )
    qP = next(x for x in rows.values() if x.title == "q∣P")
    qN = next(x for x in rows.values() if x.title == "q∣N")
    proof = next(x for x in rows.values() if qP.code in x.basis)
    graph = next(t["graph"] for t in tasks if t["code"] == proof.code)
    assert graph["gaps"] and len(graph["nodes"]) == 10
    assert graph["nodes"][5]["evidence"] == [qN.code]
    assert graph["nodes"][6]["evidence"] == [qP.code]
    assert graph["nodes"][5]["depends"] != graph["nodes"][6]["depends"]
    assert (
        "素因子" in qN.body
        and "全部素数" in qP.body
        and qP.shorthand
        and not qN.shorthand
    )
    ids = {qP.code, qN.code, proof.code}
    for _ in range(len(rows)):
        before = len(ids)
        ids.update(k for code in list(ids) for k in rows[code].basis)
        if len(ids) == before:
            break
    hidden = next(
        x for x in rows.values() if x.kind == "证明" and x.refs[0]["page"] == 14
    )
    for node in (qP, qN):
        hit = retrieve(
            Scope("math", "chapter-scope", "review", "review", version=v), node.title
        )
        assert hit["root"] == node.code and hit["citations"][0]["page"] == 15
    scope = Scope("math", "chapter-scope", "guide", "guided", qP.topic, v, qP.code)
    assert retrieve(scope)["status"] == "closed"

    def review(action, codes):
        return client.post(
            f"/api/course-library/{v}/review",
            json={
                "action": action,
                "codes": list(codes),
                "note": "隔离验收模拟，不代表教师真实审核",
                "confirmed": True,
                "confirm_proof": True,
                "allow_hints": True,
            },
        )

    assert review("publish", ids).status_code == 409
    assert review("verify", ids | {hidden.code}).status_code == 200
    assert review("publish", ids).status_code == 200
    assert submit(v, proof)["outcome"] == "ready"
    assert submit(v, hidden)["outcome"] == "closed"
    assert submit(v, hidden, True) == {"status": "closed"}
    for x in (qP, qN, proof):
        for i in (1, 2, 3):
            hint = submit(v, x, True, i)
            assert hint == {
                "status": "hint",
                "hint": x.hints[i - 1],
                "source": {"revision": 1, "page": 15},
            }
    assert submit(v, qP, True, 4) == {"status": "closed"}
    assert not db.one("SELECT 1 FROM proof_attempts")
    assert review("withdraw", []).status_code == 200
    assert retrieve(scope)["status"] == "closed"
