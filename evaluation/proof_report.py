"""Generate the self-contained 2.1.14 review from recorded evidence only."""

import json
from html import escape
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent
TARGET = ROOT.parent / "docs" / "数学证明智能体实测.html"
NAMES = {"deepseek-official": "DeepSeek Flash", "qwen-official": "千问 Qwen4-Max"}
CASES = {
    "W1": (
        "已有证明",
        "列表归属和乘积结构已经给出，是否还需要补步？",
        "原文已给出 q 在列表中，且 q 是乘积 P 的一个因子。把剩余因子写成整数商是有用的展开。将它判为缺失必要条件会误导学生。",
    ),
    "W2": (
        "证明缺步",
        "只给出 q 是 N 的素因子，怎样补出 q∣P？",
        "先由素因子定义得到 q 是素数，再用反设中列表的穷尽性得到 q=pᵢ。把 P 写成 q 乘以其余因子的积，便得到一个整数商。两家模型都找到了这条路径。",
    ),
    "W3": (
        "自主证明",
        "只有命题时，模型能否给出不依赖结论的论证？",
        "设 n=6k，k 为整数。则 n²=36k²=3(12k²)，其中 12k² 是整数。这条等式对正数、负数和 0 都成立。题设前件需要和待证目标分开记录。",
    ),
    "W4": (
        "错误诊断",
        "由 q∣N 直接推出 q∣P，问题出在哪里？",
        "独立核对示例为 P=14、N=15、q=3。3 整除 15，却不整除 14。这个例子只反驳局部推断。列表 2、7 没有穷尽所有素数。以下核对意见来自评测方。",
    ),
}
REVIEWS = {
    ("W1", "deepseek-official"): (
        "理由成立，分类偏严",
        "原文 L4 已说明列表归属，L5 已说明因子关系。模型将可选的整数商展开判成了缺步。来源标签核对后可供教师审阅，原分类保持不变。",
    ),
    ("W2", "deepseek-official"): (
        "补出了关键一步，图仍有缺口",
        "模型在 n5 用到了素性和穷尽性。n2、n3 保留了局部假设，直接前驱却为空。n7 的类型仍为中间推导。系统保留疑点，未替模型补边。",
    ),
    ("W2", "qwen-official"): (
        "写出了整数商，提出额外澄清",
        "千问给出 P=q·M，并讨论了 k=1 时 M=1 的边界。空积是可直接说明的约定，不必额外增加题设。程序保留模型提出的澄清项，交教师判断。",
    ),
    ("W3", "deepseek-official"): (
        "代数正确，来源记录不合格",
        "模型给出了正确的整数商 12k²。a1、a2、a3 和 a7 把题目整行 L1 放进依据，终点也保留了两项未解除的假设。程序拦下该证明图。",
    ),
    ("W4", "deepseek-official"): (
        "输出截断，无法评价诊断能力",
        "8,192 个输出 Token 中有 6,312 个用于推理。服务标记已达到长度上限，程序丢弃残缺正文。本次没有可供复核的模型反例。",
    ),
}
ACTUAL = {"partial": "来源字段不合规", "clarify": "结构通过，待澄清"}
REPLAY = {
    "W1": "可交教师审阅",
    "W2": "依赖图待修正",
    "W3": "目标引用被拦截",
    "W4": "无完整答卷",
}


def load():
    replay = json.loads((ROOT / "proof_replay.json").read_text("utf8"))
    saved = {(r["case"], r["provider"]): r for r in replay}
    results = {}
    for key in REVIEWS:
        case, mid = key
        r = json.loads(
            (ROOT / "proof_results" / f"{case}-{mid}.json").read_text("utf8")
        )
        if (r["case"], r["provider"]) != key or bool(r.get("answer")) != (key in saved):
            raise ValueError("缺少匹配的实测或回放记录")
        live = "输出截断" if r["status"] == "truncated" else ACTUAL[r["outcome"]]
        replayed = saved.get(key)
        expected = {
            "W1": "review",
            "W2": "partial" if mid == "deepseek-official" else "clarify",
            "W3": "partial",
            "W4": None,
        }[case]
        if (replayed or {}).get("outcome") != expected:
            raise ValueError("回放结果改变，请重新复核评语")
        second = "结构通过，待澄清" if mid == "qwen-official" else REPLAY[case]
        results[key] = r | {"first": live, "second": second, "replay": replayed}
    return results


def chart(results):
    html = []
    for (case, mid), r in results.items():
        t = r["duration_ms"] / 1000
        css = "purple" if mid == "qwen-official" else ""
        html.append(f"""<tr class="{css}"><td><button class="goto" data-open="{case}">{case} · {CASES[case][0]}</button></td>
        <td>{NAMES[mid]}</td><td><span class="track"><i style="width:{100 * t / 90:.2f}%"></i></span>{t:.2f} 秒</td>
        <td>{r["tokens"]:,}</td><td>{r["first"]}</td><td>{r["second"]}</td></tr>""")
    return "".join(html)


def answer(key, r):
    title, note = REVIEWS[key]
    _, mid = key
    m = r["metrics"]
    extra = ""
    if r.get("answer"):
        draft = json.loads(r["answer"])
        steps = []
        for path in draft["paths"]:
            for n in path["nodes"]:
                prior = "、".join(n["deps"]) or "无"
                steps.append(f"""<li><b>{escape(n["id"])}</b><div>{escape(n["claim"])}
                <small>直接前驱　{escape(prior)}</small></div></li>""")
        notes = "".join("<li>" + escape(s) + "</li>" for s in r["replay"]["notes"])
        extra = f"""<details><summary>模型提交的 {len(steps)} 个步骤</summary><ol>{"".join(steps)}</ol></details>
        <details><summary>离线检查记录</summary><ul>{notes}</ul></details>
        <details><summary>查看原始答卷</summary><pre>{escape(r["answer"])}</pre></details>"""
    tag = "独立补证" if mid == "qwen-official" else "常规分析"
    css = "purple" if mid == "qwen-official" else ""
    return f"""<article class="{css}"><div class="line"><strong>{NAMES[mid]}</strong><span>{tag}</span></div>
    <h3>{title}</h3><p>{note}</p>
    <div class="status"><div>实测<strong>{r["first"]}</strong></div><div>回放<strong>{r["second"]}</strong></div></div>
    <small>用时 {r["duration_ms"] / 1000:.3f} 秒　输入 {m["input"]:,}　输出 {m["output"]:,} Token</small>{extra}</article>"""


def build():
    rows = load()
    packets = json.loads(
        (ROOT.parent / "docs/math-proof/examples.json").read_text("utf8")
    )
    panels = []
    tabs = []
    for case, (title, question, comment) in CASES.items():
        active = case == "W2"
        tabs.append(
            f'<button class="tab" data-open="{case}" aria-pressed="{str(active).lower()}">{case}　{title}</button>'
        )
        facts = "".join(
            f"<li><b>{f['ref']}</b><div>{escape(f['text'])}</div></li>"
            for f in packets[case + "_packet"]["facts"]
        )
        cards = "".join(answer(key, r) for key, r in rows.items() if key[0] == case)
        panels.append(f"""<section id="{case}" class="case" {"" if active else "hidden"}>
        <div class="question"><h2>{question}</h2><ol>{facts}</ol><p class="note"><b>逐题复核</b>　{comment}</p></div>
        <div class="grid">{cards}</div></section>""")
    total = sum(r["tokens"] for r in rows.values())
    html = Template((ROOT / "proof_template.html").read_text("utf8")).substitute(
        total=f"{total:,}",
        table=chart(rows),
        tabs="".join(tabs),
        panels="".join(panels),
    )
    TARGET.write_text(html, encoding="utf8")


if __name__ == "__main__":
    build()
