"""Offline, extractive proof review for complete, anchored course imports."""

import re


def product_graph(ref, items):
    """Recover the two independent reasons for divisibility from the scoped original."""
    reasons = {
        x["code"].rsplit("-", 1)[-1]: x["code"]
        for x in items
        if x["kind"] == "证明依据"
    }
    if not {"factor", "product"} <= reasons.keys():
        return []
    # Each step is a literal span. Fall back to the general extraction if any is absent.
    parts = [
        (r"假设.+?所有的素数", "反设", [], None, "这张清单在反设下包含了哪些数？"),
        (r"构造整数.+?\+\s*1", "构造", [1], None, "新整数与原乘积相差多少？"),
        (
            r"根据假设.+?一个合数",
            "分类",
            [1, 2],
            None,
            "新整数比清单上的每个数都大，结合反设能排除哪种可能？",
        ),
        (
            r"故存在一个素因子\s*[\w𝑎-𝑧]",
            "选取素因子",
            [3],
            None,
            "哪个定理保证存在这样的因子？",
        ),
        (
            r"满足.+?中的一个",
            "清单归属",
            [1, 4],
            None,
            "为什么这个因子一定在最初的清单内？",
        ),
        (
            r"[\w𝑎-𝑧]\s*[∣|]\s*[(（][^)）]+[)）]",
            "整除新数",
            [4],
            "factor",
            "回忆素因子的定义，可以写出哪条整除关系？",
        ),
        (
            r"[\w𝑎-𝑧]\s*[∣|]\s*[(（][^)）]+[)）]",
            "整除乘积",
            [5],
            "product",
            "哪个乘数恰好是选中的素因子？",
        ),
        (
            r"根据整除的性质.+?即\s*1",
            "取差",
            [2, 6, 7],
            None,
            "两个整除式同时成立时，差满足什么性质？",
        ),
        (r"但.+?不可能的", "矛盾", [4, 8], None, "素因子的大小和这条整除关系相容吗？"),
        (r"故假设不成立", "反证收束", [1, 9], None, "被排除的假设对应什么结论？"),
    ]
    cursor = 0
    nodes = []
    for i, (pattern, role, prior, reason, hint) in enumerate(parts, 1):
        m = re.compile(pattern, re.DOTALL).search(ref["raw"], cursor)
        if not m:
            return []
        cursor = m.end()
        nodes.append(
            {
                "id": f"s{i}",
                "text": m[0],
                "role": role,
                "depends": [f"s{j}" for j in prior],
                "page": ref["page"],
                "hint": hint,
                "source": "课件原文",
                "start": ref["start"] + m.start(),
                "end": ref["start"] + m.end(),
                "evidence": [reasons[reason]] if reason else [],
            }
        )
    return nodes


def inspect_source(items, anchors, version):
    root = items[0]
    refs = [a for a in anchors if a["code"] == root["code"]]
    graph = {
        "kind": "course-review",
        "version": version,
        "root": root["code"],
        "basis": root["basis"],
        "nodes": [],
        "gaps": [],
        "pitfalls": [],
        "supplement": None,
        "verification": "待核验",
        "method": "本机原文分析",
    }
    graph["claim"] = (
        next((x["code"] for x in items[1:] if x["kind"] != "证明依据"), None)
        if root["kind"] == "证明"
        else root["code"]
    )
    if root["kind"] != "证明":
        graph["gaps"].append("本段只有命题，未匹配到独立证明。请确认是否需要补证。")
        graph["pitfalls"].append("定位原命题的全部条件，避免省略适用范围。")
        return graph
    if not graph["claim"]:
        graph["gaps"].append("没有绑定待证命题，请核对先修关系。")
    previous = None
    # Numbered subproofs restart the derivation. Do not make (3) depend on (2).
    for a in refs:
        for match in re.finditer(r"[^。.]+[。.]*", a["raw"]):
            text = match[0].strip()
            if not text or re.fullmatch(r"证明(?:[（(]续[）)])?[。.]*", text):
                continue
            if re.match(r"^[（(]\d+[）)]", text):
                previous = None
            role = "推导"
            if re.search("矛盾|不可能|不成立", text):
                role = "反证收束"
            elif re.search("假设|不妨设|设定|设有", text):
                role = "假设"
            elif re.search("根据|定义|性质|已知", text):
                role = "引用依据"
            elif re.search("可得|因此|即得证|所以|从而", text):
                role = "结论"
            key = f"s{len(graph['nodes']) + 1}"
            start = a["start"] + match.start() + match[0].index(text)
            node = {
                "id": key,
                "role": role,
                "text": text,
                "page": a["page"],
                "start": start,
                "end": start + len(text),
                "evidence": [
                    x["code"]
                    for x in items[1:]
                    if x["kind"] == "证明依据" and "∣" in text
                ],
                "depends": [previous] if previous else [],
                "source": "课件原文",
                "hint": f"第 {a['page']} 页，"
                + (
                    {
                        "假设": "这里暂时引入了什么假设？",
                        "反证收束": "哪两条结论不能同时成立？",
                        "引用依据": "引用的定义或性质有哪些条件？",
                        "结论": "结论是否覆盖了原命题的范围？",
                    }.get(role, "这一步如何由前面的等式或条件推出？")
                ),
            }
            graph["nodes"].append(node)
            previous = key
            if re.search("显然|易知|易得|同理|略去|从略|不难", text):
                graph["gaps"].append(
                    f"第 {a['page']} 页 {key} 有省略性措辞，请核对中间推导。"
                )
    t = re.sub(r"\s+", "", root["body"])
    if "任一公倍数" in t and "素因子分解" in t:
        graph["gaps"].append(
            "核对任意公倍数可能包含的额外素因子。可将素数清单扩展到包含该公倍数的全部素因子，缺少的指数补零。"
        )
    if "反证" in t or "矛盾" in t or "不成立" in t:
        graph["pitfalls"].append("区分反证假设与已证事实，检查矛盾能否排除该假设。")
    if "∣" in t or "∤" in t:
        graph["pitfalls"].append("整除具有方向性，逐一核对因子和被整除数。")
    if "归纳" in t:
        graph["pitfalls"].append("逐项核对归纳起点、递推范围与归纳假设。")
    if "最小正整数" in t:
        graph["gaps"].append("核对新构造的整数是否严格更小、仍为正且具有同一性质。")
    if "是一个合数" in t and "所有的素数" in t:
        if len(refs) == 1:
            graph["nodes"] = product_graph(refs[0], items) or graph["nodes"]
        graph["gaps"].append(
            "说明新数为何大于清单中每个素数，再结合反证假设说明其为合数。"
        )
        graph["pitfalls"].append(
            "不能直接将乘积加一当作素数。两个整除式分别依赖素因子的定义与清单完备假设。"
        )
    if not graph["pitfalls"]:
        graph["pitfalls"].append("核对各步所用变量的取值范围与命题条件。")
    if not graph["nodes"]:
        graph["gaps"].append("原文没有可提取的推理步骤，请检查段落边界。")
    return graph
