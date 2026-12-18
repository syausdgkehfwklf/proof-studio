"""Read the independently built draft, check the source and write reproducible audit files."""

import re
from collections import Counter
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from backend import course_store as kb
from backend import db
from backend.course_search import Scope, retrieve
from backend.materials import build, extract, ingest, proofs

OUT = db.ROOT / "docs" / "chapter-01"


def match_text(text):
    return Counter(re.sub(r"\s+", "", text))


def cell(s):
    return s.replace("\n", " ").replace("|", "∣")


def write(name, lines):
    (OUT / name).write_text("\n".join(lines) + "\n", encoding="utf8")


def audit(path):
    original = path.read_bytes()
    digest = extract.digest(original)
    s = db.one(
        """SELECT id,latest_version,original FROM material_imports
        WHERE material='chapter-01-full' AND course='math' AND digest=%s""",
        (digest,),
    )
    assert original == s["original"]
    v = build.edition_row(s["latest_version"])
    assert v["state"] == "draft" and v["digest"] == digest
    book = build.restore(v)
    hashes = kb.validate(book)
    physical = PdfReader(BytesIO(original))
    pages = ingest.read_pages(s["id"])
    assert len(physical.pages) == len(pages) == len(book.pages) == 79
    with db.connect() as con:
        rows = kb.entries(con, v["id"])
    assert all(hashes[k] == x["content_hash"] for k, x in rows.items())
    assert not db.one(
        "SELECT 1 FROM kb_entries WHERE version=%s AND (embedding IS NULL OR terms IS NULL OR verification<>'待核验')",
        (v["id"],),
    )
    items = {e.code: e for e in book.entries}
    meta = v["origin"]["pages"]
    risks = []
    failures = []
    mismatches = []
    counts = Counter()
    summary = [
        "# 第一章逐页清单",
        "",
        f"原件《{path.name}》 · 版本 v{v['revision']} · 资料编号 {v['material']}。",
        f"原件 SHA-256 为 `{digest}`。",
        "",
        "逐页检查原图、文字偏移、框选范围、数学符号行、知识点覆盖及引用。第二种提取器 pypdf 仅核对非空白字符及出现次数，字符相同也可能有上下标、分数或顺序差异。状态表示解析质量，全部条目另待教师审核。",
        "",
        "|页|标题与用途|文字行|公式行|图表|条目编号|对读|状态|",
        "|---:|---|---:|---:|---:|---|---|---|",
    ]
    for i, (raw, p, m) in enumerate(zip(book.pages, pages, meta, strict=True), 1):
        assert i == p["number"] == raw.number == m["page"]
        assert raw.raw == p["raw"] and raw.image.startswith(b"\x89PNG")
        assert extract.digest(raw.image + raw.raw.encode()) == p["hash"]
        assert v["origin"]["page_hashes"][i - 1] == kb.fingerprint(
            [p["hash"], p["detail"]]
        )
        lines = p["detail"]["blocks"]
        objects = p["detail"]["objects"]
        assert lines and all(raw.raw[b["start"] : b["end"]] == b["text"] for b in lines)
        assert all(
            0 <= b["box"][0] <= b["box"][2] <= 1
            and 0 <= b["box"][1] <= b["box"][3] <= 1
            for b in lines + objects
        )
        alt = physical.pages[i - 1].extract_text() or ""
        diff = match_text(alt) != match_text(raw.raw)
        if diff:
            mismatches.append(i)
        here = [k for k, x in items.items() if i in {r["page"] for r in x.refs}]
        assert bool(here) == (m["role"] == "教学内容"), i
        status = (
            "失败"
            if p["status"] == "failed"
            else "待复核"
            if m["issues"] or diff
            else "成功"
        )
        counts[status] += 1
        if status == "失败":
            failures.append(i)
        if status == "待复核":
            risks.append(i)
        summary.append(
            f"|{i}|{cell(m['title'])} · {m['role']}|{len(lines)}|{sum(b['formula'] for b in lines)}|{len(objects)}|{', '.join(here) or '归档'}|{'差异' if diff else '一致'}|{status}|"
        )
    assert sum(counts.values()) == 79 and not failures
    summary.insert(
        4,
        f"共 79 页。成功 {counts['成功']} 页，待复核 {counts['待复核']} 页，失败 {counts['失败']} 页。",
    )
    OUT.mkdir(exist_ok=True, parents=True)
    write("逐页清单.md", summary)
    tasks = db.all_rows(
        "SELECT * FROM material_proofs WHERE version=%s ORDER BY code", (v["id"],)
    )
    assert {t["code"] for t in tasks} == proofs.targets(rows)
    assert all(t["status"] == "ready" for t in tasks)
    nodes = 0
    gaps = []
    for task in tasks:
        graph = task["graph"]
        assert graph["version"] == v["id"] and task["code"] == graph["root"]
        ids = set()
        for node in graph["nodes"]:
            assert (
                book.pages[node["page"] - 1].raw[node["start"] : node["end"]]
                == node["text"]
            )
            assert set(node["depends"]) <= ids
            ids.add(node["id"])
            nodes += 1
        if graph["gaps"]:
            gaps.append("- " + task["code"] + "　" + " ".join(graph["gaps"]))
    spans = sum(len(x.refs) for x in items.values())
    kinds = Counter(x.kind for x in items.values())
    topics = len({x.topic for x in items.values()})
    catalog = [
        "# 第一章知识点与证明目录",
        "",
        f"共 {topics} 组主题、{len(items)} 条记录、{spans} 处原文引用。按教学段落计数，例题、讲解和练习也可以成为独立主题。证明和证明依据归入关联命题。",
        "",
        "、".join(f"{k} {c} 条" for k, c in kinds.items()) + "。",
        "",
        f"本机证明分析共 {len(tasks)} 份，核对了 {nodes} 处原文定位。推断的依赖与证明缺步都需教师确认。",
        "",
    ]
    section = None
    for k, x in items.items():
        section_name = meta[x.refs[0]["page"] - 1]["section"]
        if section_name != section:
            section = section_name
            catalog += [
                "",
                "## " + section,
                "",
                "|页码|编号|类型|条目|关联命题或先修建议|",
                "|---|---|---|---|---|",
            ]
        catalog.append(
            "|"
            + "|".join(
                [
                    "、".join(dict.fromkeys(str(r["page"]) for r in x.refs)),
                    k,
                    x.kind,
                    cell(x.title),
                    "、".join(x.basis) or "—",
                ]
            )
            + "|"
        )
    catalog += [
        "",
        "## 需检查的推理与省略",
        "",
        "以下内容是自动提示，不代表原证明已判错。",
        "",
        *gaps,
    ]
    write("知识点目录.md", catalog)
    # Compare with the pilot only after completing the fresh extraction and its checks.
    pilot = db.one(
        "SELECT id,state FROM kb_versions WHERE course='math' AND material='chapter-01' AND revision=1"
    )
    old = db.all_rows(
        "SELECT page,raw FROM kb_pages WHERE version=%s ORDER BY page", (pilot["id"],)
    )
    assert [p["page"] for p in old] == list(range(10, 16))
    oldcount = db.one(
        "SELECT count(*) n FROM kb_entries WHERE version=%s", (pilot["id"],)
    )["n"]
    assert oldcount == 22
    pilot_diff = [
        p["page"]
        for p in old
        if match_text(p["raw"]) != match_text(book.pages[p["page"] - 1].raw)
    ]
    scope = Scope("math", book.material, "review", "review", version=v["id"])
    queries = []
    for q in (
        "q∣P",
        "q∣N",
        "第15页素数有无穷多个原文",
        "第12页整除的性质原文",
        "第18页算术基本定理原文",
    ):
        hit = retrieve(scope, q)
        assert hit["status"] == "found", (q, hit["status"])
        citations = hit["citations"]
        assert all(
            r["version"] == v["id"]
            and r["digest"] == digest
            and book.pages[r["page"] - 1].raw[r["start"] : r["end"]] == r["raw"]
            for r in citations
        )
        if q.startswith("q"):
            assert items[hit["root"]].title == q
        else:
            assert not hit["items"] and all(
                r["page"] == int(re.search(r"\d+", q)[0]) for r in citations
            )
        queries.append(
            f"|{q}|{hit['root']}|{'、'.join(dict.fromkeys(str(a['page']) for a in citations))}|v{v['revision']}|"
        )
    assert retrieve(scope, "q∣P 的课件原文")["status"] == "shorthand"
    assert retrieve(scope, "P∣q")["status"] != "found"
    assert retrieve(scope, "q∣N 所以 q∣P")["status"] != "found"
    for n in (11, 17, 68):
        proof = next(
            x for x in items.values() if x.kind == "证明" and x.refs[0]["page"] == n
        )
        assert [r["page"] for r in proof.refs] == [n, n + 1]
    assert all(
        retrieve(Scope("math", book.material, aud, stage, x.topic, v["id"], x.code))[
            "status"
        ]
        == "closed"
        for x in items.values()
        if x.title == "q∣P"
        for aud, stage in (("proof", "prepare"), ("guide", "guided"))
    )
    write(
        "检索与出处.md",
        [
            "# 第一章检索与出处对照",
            "",
            f"当前整章为 {v['material']} v{v['revision']}，仅以教师复核范围查询。全部 {spans} 处引用均能按原页和字符范围回读，{nodes} 个分析片段逐项回读一致。",
            "",
            "|查询|命中编号|引文所在页|版本|",
            "|---|---|---|---|",
            *queries,
            "",
            "第 15 页原文直接写乘积。P 是整理稿简写，要求查找含 P 的原句时系统明确标注简写。q∣N 依据素因子的定义。q∣P 还需要全部素数已列出这一反设。倒写为 P∣q，或仅由 q∣N 推出 q∣P，均不作为正确关系命中。",
            "",
            "第 11–12 页、第 17–18 页、第 68–69 页分别保留为连续证明。检索续页原句时只返回该页引用。",
            "",
            f"六页试点仍含 {oldcount} 条，版本状态为 {pilot['state']}。逐页比较非空白字符与次数，出现差异的页码为 {pilot_diff or '无'}。本轮先完成整章整理，再读取独立试点比对。",
            "",
            "已检查工作库的证明角色和模拟导学身份。两者读取未发布的整章草稿均被拒绝。隔离环境的发布前后检查另见验收报告。",
        ],
    )
    print(
        dict(counts),
        risks,
        mismatches,
        pilot_diff,
        dict(kinds),
        topics,
        spans,
        nodes,
        len(tasks),
        len(gaps),
    )


if __name__ == "__main__":
    audit(Path.home() / "Desktop/第一章 基础知识.pdf")
