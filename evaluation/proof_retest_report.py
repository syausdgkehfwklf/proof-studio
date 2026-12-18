"""Offline paired audit of the two 2.1.14 DeepSeek runs. No database or model calls."""

import json
from hashlib import sha256
from html import escape
from pathlib import Path
from statistics import median

from backend.proof import checks, providers
from backend.proof.contracts import PRIMARY, Draft, decode
from backend.proof.ingest import parse_candidate

from . import proof_trial as trial

ROOT = Path(__file__).resolve().parent
TARGET = ROOT.parent / "docs" / "数学证明智能体复测.html"
NAMES = {"W1": "已有证明", "W2": "证明缺步", "W3": "自主证明", "W4": "错误诊断"}
CASES = {
    "existing": "已有证明",
    "gap": "缺步",
    "statement": "仅有命题",
    "error": "错误推断",
}
OUTCOMES = {"review": "可交教师审阅", "partial": "结果不完整", "clarify": "待教师澄清"}
BASELINE = "6535cf17df41e7a524383e402ab1054e4162a224b2d0035fdd16b4f7f2438e81"


def read(case, v2):
    folder = trial.RETEST_RESULTS if v2 else trial.RESULTS
    record = json.loads((folder / f"{case}-{PRIMARY}.json").read_text("utf8"))
    packet = trial.material(case)
    system = providers.prompts("proof-prompt/2" if v2 else "proof-prompt/1")[0]
    digest = trial.check_payload(case, PRIMARY, system, packet.model_dump_json(), v2=v2)
    if (
        record["case"] != case
        or record["provider"] != PRIMARY
        or record["prompt_sha256"] != digest
        or record["trigger_name"] != "primary"
        or record["options"]["max_tokens"] != 8192
        or record["model"] != "deepseek-flash"
        or (v2 and record["prompt_version"] != "proof-prompt/2")
    ):
        raise ValueError("材料、模型或预算与预设不一致")
    m = record["metrics"]
    if m.get("total") != record["tokens"] or (
        m.get("total") and m["input"] + m["output"] != m["total"]
    ):
        raise ValueError("用量不符")
    result = record | {
        "complete": bool(record.get("answer")),
        "strict": False,
        "graph": False,
        "draft": None,
        "reason": "无完整答卷",
        "edits": [],
    }
    if not result["complete"]:
        return result
    try:
        data = decode(record["answer"])
        draft = Draft.model_validate(data)
        result["strict"] = True
    except ValueError:
        try:
            draft, result["edits"] = parse_candidate(record["answer"], packet)
        except ValueError:
            result["reason"] = "结构未通过"
            return result
    result["draft"] = draft.model_dump()
    inspected = checks.inspect(draft, packet, case != "W3")
    if inspected.failure:
        place = " · " + inspected.failure.at if inspected.failure.at else ""
        result["reason"] = (
            f"{inspected.failure.step}{place}　{inspected.failure.reason}"
        )
    elif inspected.summary.graph == "consistent":
        result.update(graph=True, reason="依赖图结构一致")
    else:
        result["reason"] = "未形成完整路径"
    return result


def results():
    before = b"".join(p.read_bytes() for p in sorted(trial.RESULTS.glob("*.json")))
    if sha256(before).hexdigest() != BASELINE:
        raise ValueError("首轮档案与复测前不一致")
    pairs = {k: (read(k, False), read(k, True)) for k in NAMES}
    for first, second in pairs.values():
        if first["options"] != second["options"]:
            raise ValueError("模型参数已变更")
    return pairs


def summary(rows):
    return {
        "complete": sum(x["complete"] for x in rows),
        "strict": sum(x["strict"] for x in rows),
        "review": sum(x["outcome"] == "review" for x in rows),
        "graph": sum(x["graph"] for x in rows),
        "duration_ms": sum(x["duration_ms"] for x in rows),
        "median_ms": median(x["duration_ms"] for x in rows),
        **{
            key: sum(x["metrics"][key] for x in rows)
            for key in ("input", "output", "total", "reasoning", "cached")
        },
    }


def display(row):
    if not row["complete"]:
        return "长度截断" if row["status"] == "truncated" else "未返回完整答案"
    if not row["strict"]:
        return "原始格式未通过"
    if row["outcome"] == "partial" and row.get("resume", {}).get("step") == "T6":
        return "数学检查拦截"
    return OUTCOMES[row["outcome"]]


def card(r, version):
    m = r["metrics"]
    label = "第一版" if version == 1 else "第二版"
    details = ""
    draft = r["draft"]
    if draft:
        nodes = [n for p in draft["paths"] for n in p["nodes"]]
        lines = []
        for n in nodes:
            text = escape(n["claim"])
            pre = "、".join(n["deps"]) or "无"
            lines.append(
                f"""<li><b>{escape(n["id"])}</b><div>{text}<small>直接前驱　{pre}　·　{n["origin"]}</small></div></li>"""
            )
        issues = "".join(
            f"<p><b>{escape(i['at'] or '问题')}</b>　{escape(i['detail'])}</p>"
            for i in draft["issues"]
        )
        normalized = (
            "<small>本地已核对来源标签。原始文字见答卷。</small>" if r["edits"] else ""
        )
        details = f"""<details><summary>{CASES[draft["case"]]}　·　{len(nodes)} 个节点</summary>
        {normalized}<ol>{"".join(lines)}</ol>{issues}</details>"""
    if r.get("answer"):
        details += f"<details><summary>查看原始答卷</summary><pre>{escape(r['answer'])}</pre></details>"
    return f"""<article class="v{version}"><div class="line"><strong>{label}</strong>
        <span>{display(r)}</span></div><h3>{r["duration_ms"] / 1000:.3f} 秒　·　{m["total"]:,} Token</h3>
        <small>输入 {m["input"]:,}　输出 {m["output"]:,}　其中推理 {m["reasoning"]:,}</small>
        <p class="verdict">当前程序回放　{escape(r["reason"])}</p>{details}</article>"""


NOTES = {
    "W1": (
        "已给出的理由被正确保留",
        "原文已经说明 q 属于穷尽列表，也是 P 的因子。第一版把展开整数商误判为必要缺步。第二版保留了五行教师原文，按已有证明处理。d1 和 d2 说明如何取整数商 M，并在 k=1 时取 M=1。",
    ),
    "W2": (
        "关键前提已连回反设",
        "第一版的 n2、n3 保留假设却没有直接前驱。第二版将定义与前提依次连接，n5 用 n1 的穷尽性和 n4 的素性得到 q=pᵢ。n6 再用乘积定义推出 q∣P，保留了原结论 L4。",
    ),
    "W3": (
        "已知、假设和结论分开记录",
        "第一版把整道待证命题当作引用依据。第二版单列整数条件和 6∣n 的临时假设，推出 n=6k 及 n²=3(12k²)，另证 12k² 为整数。dis1 解除假设，最终结论未引用目标行。",
    ),
    "W4": (
        "定位到 L4，修正仍缺少反设",
        "第二版识别了“由 q∣N 直接推出 q∣P”这一无效推断。它从 L2、L3 推出 q∤P 在该范围内成立，却说材料中没有 q∣P 的独立依据。遗漏的正是 L1 的穷尽性。系统因“命题为假”的标记与证明路径并存而拦截，具体数学原因由逐题复核发现。",
    ),
}
FIX = """<div class="explain"><h3>评测方复核　·　两条推理为何能同时出现</h3>
<div class="twoway"><div><b>用反设 L1 补正 L4</b><p>q 是素数。若列表穷尽所有素数，则 q 是列表中的某一项，乘积 P 中含有因子 q。</p><strong>q ∣ P</strong></div>
<div><b>单看构造 L2 和素因子 L3</b><p>q ∣ N，N=P+1。若 q 也整除 P，就会整除 1，与素数 q 大于 1 矛盾。</p><strong>q ∤ P</strong></div></div>
<p>两条推理合在一起揭示了穷尽假设的矛盾。局部反例可取 P=14、N=15、q=3。3 整除 15，却不整除 14。列表 2、7 没有穷尽素数，这个例子只检验 L4 的直接推断。</p></div>"""


def build():
    pairs = results()
    before, after = (summary(col) for col in zip(*pairs.values(), strict=True))
    replay = json.loads((ROOT / "proof_replay_v2.json").read_text("utf8"))
    if {r["case"]: r["outcome"] for r in replay} != {
        k: b["outcome"] for k, (_, b) in pairs.items()
    }:
        raise ValueError("回放状态与实测不一致")
    if (
        before["strict"],
        after["strict"],
        after["review"],
        pairs["W4"][1]["outcome"],
    ) != (0, 4, 3, "partial"):
        raise ValueError("数据发生变化，请重新核对评语")
    template = (ROOT / "proof_template.html").read_text("utf8")
    style = template.split("<style>")[1].split("</style>")[0]
    script = template.split("<script>")[1].split("</script>")[0]
    policy = next(
        line for line in template.splitlines() if "Content-Security-Policy" in line
    )
    table = []
    tabs = []
    panels = []
    for case, (a, b) in pairs.items():
        name = NAMES[case]
        title, explanation = NOTES[case]
        table.append(f"""<tr><td><button class="goto" data-open="{case}">{case} · {name}</button></td>
        <td>{display(a)}</td><td class="{"bad" if case == "W4" else "pass"}">{display(b)}</td>
        <td>{a["duration_ms"] / 1000:.3f} → {b["duration_ms"] / 1000:.3f}</td>
        <td>{a["tokens"]:,} → {b["tokens"]:,}</td></tr>""")
        tabs.append(
            f'<button class="tab" data-open="{case}" aria-pressed="{str(case == "W4").lower()}">{case}　{name}</button>'
        )
        question = trial.material(case)
        facts = "".join(
            f"<li><b>{f.ref}</b><div>{escape(f.text)}</div></li>"
            for f in question.facts
        )
        panels.append(f"""<section id="{case}" class="case" {"" if case == "W4" else "hidden"}>
        <div class="question"><h2>{title}</h2><small>{escape(question.objective)}　{escape(question.focus)}</small>
        <ol>{facts}</ol><p class="note"><b>复核意见</b>　{explanation}</p>{FIX if case == "W4" else ""}</div>
        <div class="grid">{card(a, 1)}{card(b, 2)}</div></section>""")
    css = """
    .v1{--accent:#51657d;--tint:#edf1f6}.pass{color:#006952;font-weight:bold}.bad{color:#a24922;font-weight:bold}
    .verdict{padding:12px 14px;background:var(--tint);border-radius:10px;margin-top:14px}
    .twoway{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:12px 0}
    .twoway div{background:#eff5f9;border-radius:12px;padding:16px}
    .twoway div+div{background:#fcf3e8}.twoway strong{font:italic 24px Georgia;display:block;margin-top:8px}
    article p{overflow-wrap:anywhere}.explain p{margin-top:6px}tr td:nth-child(2){color:#5c6b72;font-weight:normal}
    @media(max-width:760px){.twoway{grid-template-columns:1fr}tr{grid-template-columns:1fr}
      td:nth-child(2):before{content:"第一版　"}td:nth-child(3):before{content:"第二版　"}
      td:nth-child(4):before{content:"耗时（秒）　"}td:nth-child(4):after{content:""}
      td:nth-child(5):before{content:"Token　"}}
    """
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">{policy}
    <title>数学证明智能体 · 两轮对照</title><style>{style}{css}</style>
    <header><div class="inner"><div class="line"><strong>知序　/　教学智能体</strong><span>2.1.14　·　2026.12.17</span></div>
    <h1>数学证明智能体复测</h1><p>DeepSeek Flash · 两版提示词分别回答同样的四道自编题。千问的独立补证不计入对照。</p></div></header>
    <main><div class="stats"><div>完整回答<b>{before["complete"]} → {after["complete"]} <em>/ 4</em></b></div>
    <div>原始格式通过<b>{before["strict"]} → {after["strict"]} <em>/ 4</em></b></div>
    <div>可交教师审阅<b>{before["review"]} → {after["review"]} <em>/ 4</em></b></div>
    <div>本轮 Token<b>{after["total"]:,}</b></div></div>
    <section class="block"><h2>三题可审阅，错误诊断仍需修正</h2>
    <small>箭头左侧为第一版，右侧为第二版。按真实提交时的状态统计，未用后续回放替换首次结果。</small>
    <div class="scroll"><table aria-label="逐题对照"><thead><tr><th>题目</th><th>第一版</th><th>第二版</th>
    <th>耗时（秒）</th><th>Token</th></tr></thead><tbody>{"".join(table)}</tbody></table></div>
    <p class="note">两轮调用总耗时从 {before["duration_ms"] / 1000:.3f} 秒增至 {after["duration_ms"] / 1000:.3f} 秒。
    总用量从 {before["total"]:,} 降至 {after["total"]:,} Token。每题每轮只测一次，结果只描述这组样本。</p></section>
    <h2 id="review">逐题审阅</h2><nav aria-label="选择题目">{"".join(tabs)}</nav>{"".join(panels)}
    <footer>每次输出上限 8,192 Token。未自动重试或切换模型。原始答卷与回放检查分开展示。可审阅的证明仍待教师核验，未发布到课堂。</footer>
    </main><script>{script}</script></html>"""
    TARGET.write_text(page, encoding="utf8")


if __name__ == "__main__":
    build()
