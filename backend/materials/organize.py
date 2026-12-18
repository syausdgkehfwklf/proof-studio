"""Build a section tree from page geometry, semantic labels and verbatim ranges."""

import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from .. import library, notation
from ..course_store import Edition, Entry, Page, fingerprint
from .extract import FOOTER
from .layout import normalize_layout

HEADER = re.compile(
    r"^(书面作业|编程作业|练习题?|习题|例题?|定理|引理|命题|定义|推论|证明|作业|性质)(?=$|[\s(（.。:：\d])"
)
SENSITIVE = re.compile(r"(?:密码|口令|密钥)(?:为|[：:])")
STATEMENTS = {"定义", "推论", "定理", "命题", "引理", "性质"}
EXAMPLES = {
    "例": "例题",
    "习题": "练习",
    "作业": "练习",
    "练习题": "练习",
    "书面作业": "练习",
    "编程作业": "练习",
}
PROMPTS = {
    "定义": "称为定义，记作，概念的含义",
    "定理": "定理，如果条件成立则有结论",
    "例题": "举例，例如，解答如下",
    "证明": "证明，由假设推出结论，证毕",
    "练习": "课后练习，请计算或证明",
    "讲解": "课程知识的介绍与讲解",
}


@lru_cache(maxsize=2048)
def vector(text):
    return np.fromstring(library.embed(text)[1:-1], sep=",")


def predict(text):
    v = vector(text[:400])
    return max(PROMPTS, key=lambda k: float(vector(PROMPTS[k]) @ v))


def kind_of(block):
    heading = block["display"]
    match = HEADER.match(heading)
    if not match or (len(heading) > 100 and not block["white"]):
        return None
    kind = match[1]
    return EXAMPLES.get(kind, kind)


def clean_blocks(page):
    original = page["detail"]["blocks"]
    if not original:
        return []
    footer = FOOTER.fullmatch(original[-1]["text"])
    return [b for b in original if not (footer and b["box"][1] > 0.946)]


def page_role(blocks, n):
    if not blocks:
        return "待辨认"
    heading = blocks[0]["display"]
    if re.match(
        r"^(章节?目录|目录|课程大纲|提纲|本章内容|Contents)$", heading, re.IGNORECASE
    ):
        return "目录"
    if re.match(r"^(谢谢|致谢|感谢|结束|Questions|Thank)", heading, re.IGNORECASE):
        return "结束页"
    if (
        re.match(
            r"^(Section\d+|第[一二三四五六七八九十\d]+[章节])", heading, re.IGNORECASE
        )
        and len(blocks) <= 3
    ):
        return "章节扉页"
    if (
        n == 1
        and not any(kind_of(b) for b in blocks)
        and len(blocks) < 9
        and not any(b["formula"] for b in blocks)
    ):
        return "封面"
    return "教学内容"


def sequence(pages):
    """Separate running titles and headers from paragraphs. Explicit continuations may change title."""
    archive = []
    groups = []
    section = ""
    for record in pages:
        n = record["number"]
        blocks = clean_blocks(record)
        role = page_role(blocks, n)
        title = blocks[0]["display"][:80] if blocks else f"第 {n} 页"
        if role == "章节扉页":
            section = " · ".join(b["display"] for b in blocks)
        info = {
            "page": n,
            "role": role,
            "section": section,
            "title": title,
            "issues": list(record["detail"]["issues"]),
        }
        if (
            role == "教学内容"
            and any(5.1 < b["size"] < 8.1 and len(b["display"]) <= 4 for b in blocks)
            and not info["issues"]
        ):
            info["issues"].append("检测到脱离基线的小字或独立下标，请核对原页")
        if any("̄" in b["text"] for b in blocks):
            info["issues"].append("含上划线符号，需核对原页余类记号")
        archive.append(info)
        if role != "教学内容":
            continue
        heads = [i for i, b in enumerate(blocks) if kind_of(b)]
        if heads and heads[0] == 0 and title == "作业" and len(heads) > 1:
            heads = heads[1:]
        if not heads or heads[0] > 1:
            heads.insert(0, 0)
        for start, end in zip(heads, heads[1:] + [len(blocks)], strict=True):
            part = blocks[start:end]
            header = part[0]["display"]
            kind = kind_of(part[0])
            explicit = bool(kind)
            if not explicit:
                if start == 0 and len(heads) > 1:
                    kind = "讲解"
                else:
                    kind = predict("".join(b["display"] for b in part))
                    info["issues"].append("无标准段标题，需确认模型建议的分类")
            continues = bool(re.search(r"\(续[^)]*\)", header))
            if (
                continues
                and groups
                and groups[-1]["kind"] == kind
                and groups[-1]["parts"][-1][0] == n - 1
            ):
                groups[-1]["parts"].append((n, part))
                continue
            if continues:
                info["issues"].append("续段缺少可确认的上页起点")
            groups.append(
                {
                    "code": f"p{n:03}-{start + 1}",
                    "kind": kind,
                    "section": section,
                    "title": title,
                    "parts": [(n, part)],
                    "explicit": explicit,
                }
            )
    return groups, archive


def content(group, pages):
    refs = []
    text = []
    formulas = []
    for n, blocks in group["parts"]:
        page = pages[n]
        start, end = blocks[0]["start"], blocks[-1]["end"]
        match = SENSITIVE.search(page.raw, start, end)
        if match:
            end = match.start()
            if not page.raw[start:end].strip():
                continue
        refs.append(
            page.fragment(group["kind"] + ("（续）" if refs else ""), start, end)
        )
        for i, b in enumerate(blocks):
            if b["start"] >= end or (
                i == 0
                and group["explicit"]
                and len(blocks) > 1
                and re.fullmatch(r"[^(:.。]{1,5}(\(.*\))?[.。:]?", b["display"])
            ):
                continue
            s = (
                b["display"]
                if b["end"] <= end
                else notation.normalize(page.raw[b["start"] : end])
            )
            if not s:
                continue
            text.append(s)
            if b["formula"]:
                formulas.extend(notation.relations(s))
                if len(s) <= 180:
                    formulas.append(s)
    joined = "\n".join(text)
    reflow = normalize_layout(joined)
    if reflow != joined:
        formulas = [
            *notation.relations(reflow),
            *(
                s
                for s in reflow.splitlines()
                if len(s) <= 240 and re.search("[≡=∏∣∤ΣΠ]", s)
            ),
        ]
    return reflow, tuple(refs), tuple(dict.fromkeys(formulas))


def prerequisite(items, kind, section, sections, text, heading):
    """Rank earlier statements. The source's own explicit link takes precedence."""
    candidates = [
        x for x in items if x.kind in STATEMENTS and sections[x.code] == section
    ]
    if not candidates:
        return ()
    if kind == "例题" and heading in candidates[-1].aliases:
        return (candidates[-1].code,)
    if kind == "证明":
        return (candidates[-1].code,)
    explicit = [x for x in candidates if len(x.title) > 1 and x.title in text]
    if explicit:
        return (explicit[-1].code,)
    if kind in ("定义", "练习"):
        return ()
    v = vector((heading + " " + text)[:350])
    scored = [
        (float(v @ vector((x.title + " " + x.body)[:350])), x.code) for x in candidates
    ]
    score, key = max(scored)
    if score >= 0.68:
        return (key,)
    return ()


def product_refs(item, product):
    """Anchor the factor choice and the membership argument independently."""
    if len(item.refs) != 1:
        return item.refs
    r = item.refs[0]
    raw = r["raw"]
    relations = list(re.finditer(r"[\w𝑎-𝑧]\s*[∣|]\s*[(（][^）)]*[）)]", raw))
    if len(relations) != 2:
        return item.refs
    evidence = relations[int(product)]
    reason = re.search(
        r"假设.+?所有的素数" if product else r"构造整数.+?素因子\s*[\w𝑎-𝑧]",
        raw,
        re.DOTALL,
    )
    membership = re.search(r"素因子.+?中的一个", raw, re.DOTALL)
    if not reason or not membership:
        return item.refs
    chosen = [reason, membership, evidence] if product else [reason, evidence]
    return tuple(
        {
            **r,
            "start": r["start"] + m.start(),
            "end": r["start"] + m.end(),
            "raw": m[0],
            "locator": "整除式"
            if m == evidence
            else "清单归属"
            if product
            else "素因子的选取",
        }
        for m in chosen
    )


def product_nodes(item, prior):
    """Detect a product-plus-one construction only where *both* relations are explicit."""
    t = re.sub(r"\s", "", item.body)
    c = re.search(r"([A-Z])=([a-z]₁[a-z]₂⋯[a-z]ₖ)\+1", t)
    f = re.search(r"素因子([a-z])满足\1是([a-z])ᵢ", t)
    if not c or not f or "所有的素数" not in t or "P" in t:
        return []
    name, prod = c.groups()
    q, p = f.groups()
    if prod != f"{p}₁{p}₂⋯{p}ₖ" or not all(
        f"{q}∣({v})" in t for v in (prod + "+1", prod)
    ):
        return []
    shorthand = f"整理时用 P 表示 {prod}。课件直接写出乘积。"
    nodes = []
    for suffix, var, expr, explanation, hints in [
        (
            "factor",
            name,
            prod + "+1",
            f"取 {name} 的素因子 {q}。由素因子的定义，{q}∣{name}。",
            (
                "题中构造了哪个新整数？",
                "题中选出的素因子属于哪个数？",
                "怎样把这个数写成该因子与另一个整数的乘积？",
            ),
        ),
        (
            "product",
            "P",
            prod,
            f"假设已列出全部素数，所以素因子 {q} 必是其中某个 {p}ᵢ，因而整除整个乘积。",
            (
                "反证假设中的清单包含哪些数？",
                "这个素因子在清单中吗？",
                "怎样把对应的因子从乘积里单独提出？",
            ),
        ),
    ]:
        rel = q + "∣" + var
        nodes.append(
            Entry(
                item.code + "-" + suffix,
                item.topic,
                "证明依据",
                rel,
                explanation,
                product_refs(item, var == "P"),
                formulas=(rel, f"{q}∣({expr})"),
                basis=tuple(
                    x.code
                    for x in prior
                    if (x.kind == "定义" and x.title == "素数")
                    or (
                        var != "P"
                        and x.kind == "定理"
                        and "每个合数" in x.body
                        and "素因子" in x.body
                    )
                ),
                hints=hints,
                shorthand=shorthand if var == "P" else "",
            )
        )
    return nodes


def organize(source, records):
    if [p["number"] for p in records] != list(range(1, source["page_count"] + 1)):
        raise ValueError("课件尚未逐页解析完毕，请继续处理")
    if any(p["status"] == "failed" for p in records):
        raise ValueError("请先单独重试解析失败的页面")
    pages = {
        r["number"]: Page(r["number"], f"第 {r['number']} 页", r["raw"], r.get("image"))
        for r in records
    }
    groups, archive = sequence(records)
    items = []
    sections = {}
    for g in groups:
        body, refs, formulas = content(g, pages)
        n, blocks = g["parts"][0]
        if not refs or not body:
            archive[n - 1]["issues"].append("本段没有可安全提取的正文")
            continue
        kind = g["kind"]
        name = blocks[0]["display"]
        subject = re.search(r"\(+([\u4e00-\u9fff]{2,40})", name)
        title = subject[1] if subject and subject[1] != "续" else g["title"]
        if kind == "定理" and len(body) < 32 and not subject and "\n" not in body:
            title = body.strip("。. \n")
        if kind == "练习":
            title = name[:40]
        basis = prerequisite(items, kind, g["section"], sections, body, title)
        topic = g["code"]
        if kind == "证明" and basis:
            claim = next(x for x in items if x.code == basis[0])
            topic = claim.topic
            title = claim.title + "的证明"
        elif kind == "证明":
            archive[n - 1]["issues"].append("证明缺少关联命题")
        elif kind == "例题":
            title = title + " · " + body.split("\n")[0][:18]
        item = Entry(
            g["code"],
            topic,
            kind,
            title,
            body,
            refs,
            aliases=(g["title"], name[:80]),
            formulas=formulas,
            basis=basis,
        )
        if kind == "证明":
            extra = product_nodes(item, items)
            items.extend(extra)
            item = replace(
                item,
                basis=basis + tuple(e.code for e in extra),
                hints=(
                    "要证明的结论和已知条件分别是什么？",
                    "这一步用到了哪个定义或前提？",
                    "把这一步拆成两行，中间还需要说明什么？",
                ),
            )
        items.append(item)
        sections[item.code] = g["section"]
    if not items:
        raise ValueError("没有可建库的正文。请对照原图切换识别模式，或补充课件。")
    origin = {
        "type": "教师原始内容",
        "import_id": source["id"],
        "engine": "本机解析 + BGE-small-zh-v1.5",
        "pipeline": 2,
        "chapter": Path(source["filename"]).stem,
        "section": "整章课件",
        "pages": archive,
        "page_hashes": [fingerprint([r["hash"], r["detail"]]) for r in records],
    }
    return Edition(
        source["course"],
        source["material"],
        Path(source["filename"]).stem,
        source["digest"],
        origin,
        tuple(pages.values()),
        tuple(items),
    )
