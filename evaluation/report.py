"""Build the self-contained review from the 12 saved answers, without sending requests."""

from html import escape
from pathlib import Path
from string import Template

from .audit import load_rows, math_checks, summary
from .cases import CASES, SYSTEM
from .compare import MIDS

ROOT = Path(__file__).resolve().parent
NAMES = ("Qwen4-Max", "DeepSeek V4.1 Flash")
STYLE = ("q", "d")

# Qualitative review of this single round, separate from automatic graph validation.
NOTES = (
    (
        "奇数倍与整除的充要条件",
        "令 n=qm+r。对 a^m+1 取模后只需检查 (−1)^q a^r+1。其绝对值严格小于模数，能被整除就只能等于零。",
        "分奇偶两支给出严格上下界，另验 m=1 和 n<m。多举了 a=1 时的反例，清楚区分题设与自主证明。",
        "把两支统一为绝对值界，证明正确。题目没有给出原证明，结果却标为“模型补全”。归档时应标成自主生成。",
    ),
    (
        "两条整除关系从哪里来",
        "q∣N 源自素因子的定义。q∣P 依赖反设穷尽全部素数和 P 的构造。两支在作差处汇合，缺少任何一支都不能得到 q∣1。",
        "14 个节点。单独用最小因子证明存在性。图的两支独立，但难点栏把提前借用 q∣N 一概称为循环。单向推断缺少依据，只有依赖路径闭合才构成循环。",
        "12 个节点。用大于 1 的整数有素因子这一引理补足 A4。两支在 q_divides_1 汇合，区分了书写顺序和逻辑依赖。可提醒初学者 2 是素数，素数集合非空。",
    ),
    (
        "约去最大公因数后，解类如何计数",
        "两式有相同的整数解集。模 m/d 下的一个解类，提升为模 m 下的 d 个不同解类。d=m 时须覆盖全部剩余类。",
        "保留 B1 和 B2。用贝祖等式构造一个解，展开互素性、唯一性、提升与穷尽性证明。讨论了 d=m 和 a=0，适合逐步审阅。",
        "原文保留正确。直接使用互素线性同余唯一可解的结论，再证明不同提升的互异性和穷尽性。若尚未教过唯一解定理，需补充依据。",
    ),
    (
        "先找出无效推断，再判断下游影响",
        "在反设内可得 N 为合数，但只需 N>1 即可取素因子。C3 是首个无效推断。修复它的依据后，C4 可继续使用。",
        "用 P=6、N=7、q=7 反驳局部推断，修正了 C3。但“C1 是假设……无真伪可驳”不成立。一个有限列表不能涵盖全部素数这一事实需要证明，单个例子只能否定这个列表的穷尽性。",
        "取 P=14、N=15、q=3，即使 N 是合数也不能直接推出 q∣P。修正正确。补充说明中把排除 q=N 与 q 在列表中相提并论，须明确后者仍要依赖反设的穷尽性。",
    ),
    (
        "前 k 个素数的乘积加一是否总为素数",
        "前五个构造数是 3、7、31、211、2311，均为素数。第六个是 30031=59×509。能保证的是出现列表以外的素因子。",
        "达到 8,192 Token 输出上限，其中 6,144 用于思考。接口明确报告截断，平台未保留残缺正文。该题无法评定数学正确性，费用计入总额。",
        "给出最小反例 k=6。复算了 2311 对 2 至 47 范围内全部 15 个素数的余数，也复核了 211 和 509 的试除结果及因式分解，均一致。",
    ),
    (
        "奇素数幂同余与导学交接",
        "两因子相差 2，奇素数不能同时整除它们。可消去与 p^e 互素的因子。若 p=2，取 x=3 和 e=3，模 8 下 3²≡1，但 3 不同余于 1 或 −1。",
        "7 个节点。用互素消去完成证明，给出模 8 反例。hint 字段在告诫不要透露结论时写出了 x≡±1，直接转发会泄题。另需将“只在”改成“一个充分条件是”。",
        "9 个节点。给出指数分配解释与模 8 反例，hint 未写出最终结论。使用 v_p 时应先单列 x=±1 或约定 v_p(0)=+∞。通用引理 n7 也可从具体情形 n6 中拆出。",
    ),
)


def panel(index, info):
    return f"""<article class="{STYLE[index]}"><div class="line"><h3><i></i>{NAMES[index]}</h3>
    <span class="tag">完整回答 {info["count"]} / 6</span></div>
    <div class="metrics"><div><small>中位耗时</small><strong>{info["median"] / 1000:.2f} 秒</strong></div>
    <div><small>六次估算合计</small><strong>¥{info["cost"]:.3f}</strong></div>
    <div><small>总 Token</small><strong>{info["total"]:,}</strong></div></div>
    <small>输入 {info["input"]:,}　输出 {info["output"]:,}　其中思考 {info["reasoning"]:,}</small></article>"""


def chart(rows, metric):
    title, key = (
        ("耗时（秒）", "ms")
        if metric == 0
        else (
            ("估算费用（元）", "cost") if metric == 1 else ("总用量（Token）", "total")
        )
    )

    def value(r):
        return r[key] if metric < 2 else r["metrics"][key]

    largest = max(map(value, rows))
    table = f"""<table {"" if metric == 0 else "hidden"} aria-label="{title}"><thead><tr><th>{title}</th><th>Qwen4-Max</th><th>DeepSeek Flash</th></tr></thead><tbody>"""
    for i, c in enumerate(CASES):
        table += f"<tr><td>{c.id}　{c.skill}</td>"
        for j, r in enumerate(rows[2 * i : 2 * i + 2]):
            v = value(r)
            text = (
                f"{v / 1000:.2f}"
                if metric == 0
                else f"{v:.4f}"
                if metric == 1
                else f"{v:,}"
            )
            if r["status"] != "done":
                text += "*"
            table += f"""<td><div class="graph {STYLE[j]}"><div><i style="--width:{100 * v / largest:.2f}%"></i></div><span>{text}</span></div></td>"""
        table += "</tr>"
    return table + "</tbody></table>"


def answer_panel(r, j, note):
    status = "完整回答" if r["status"] == "done" else "输出截断"
    graph = r.get("graph")
    if graph and all(graph.values()):
        status = f"{graph['nodes']} 节点 · 结构通过"
    extra = (
        f"""<details class="answer"><summary>展开原始回答</summary><pre>{escape(r["answer"])}</pre></details>"""
        if r.get("answer")
        else ""
    )
    m = r["metrics"]
    return f"""<article class="{STYLE[j]}"><div class="line"><h3><i></i>{NAMES[j]}</h3><span class="tag">{status}</span></div>
    <small>{r["ms"] / 1000:.3f} 秒　·　{m["total"]:,} Token　·　约 ¥{r["cost"]:.6f}</small>
    <p class="note">{escape(note)}</p>{extra}</article>"""


def detail(i, c, rows):
    title, conclusion, *notes = NOTES[i]
    checks = "".join(
        f"<span><b>{i + 1:02}</b>{escape(s)}</span>" for i, s in enumerate(c.checks)
    )
    replies = "".join(
        answer_panel(r, j, notes[j]) for j, r in enumerate(rows[2 * i : 2 * i + 2])
    )
    return f"""<div class="detail" {"" if i == 0 else "hidden"}>
    <article><h3>{c.id}　{title}</h3><p>{escape(conclusion)}</p>
    <div class="checks">{checks}</div><details><summary>查看相同题面</summary><pre>{escape(c.prompt)}</pre></details></article>
    <div class="pair">{replies}</div></div>"""


def render():
    rows = load_rows()
    assert [r["status"] for r in rows] == ["done"] * 8 + ["incomplete"] + ["done"] * 3
    assert all(all(r["graph"].values()) for r in rows if "graph" in r)
    counts, *_ = math_checks()
    data = [summary(rows, mid) for mid in MIDS]
    buttons = "".join(
        f"""<button class="{"active" if i == 0 else ""}" aria-pressed="{"true" if i == 0 else "false"}">{c.id} {c.skill}</button>"""
        for i, c in enumerate(CASES)
    )
    method = f"""
    <p class="note">两款模型每轮同时接收同一道自编题。开启思考，总输出上限均为 8,192 Token，时间预算 90 秒。千问思考预算为 6,144，温度 1.0。DeepSeek 采用官方默认思考强度，未传温度。每题使用独立会话，共 12 次真实请求，无重试、备用模型、课件或学生资料。</p>
    <p class="note">每题预先列出 4 个数学核验点。第 02、06 题另用程序检查首次 JSON 解析、字段、引文与依赖图。独立证明抽查 {counts[0]:,} 组参数，同余解类核对 {counts[1]:,} 组参数，奇素数幂核对 {counts[2]:,} 个剩余类。有限枚举只能辅助发现反例。评语由开发助手复核，未经教师签审或形式化证明。</p>
    <p class="note">* 千问第 05 题被截断，保留用量和耗时，不纳入完整回答耗时中位数。其余 5 道共同完成题的耗时中位数分别为 51.46 秒与 16.78 秒。两家缓存命中量均为 0。千问输入 / 输出单价为每百万 Token 10 / 30 元，DeepSeek 空闲时段为 1 / 4 元，思考用量已含在输出中。合计约 ¥{sum(s["cost"] for s in data):.4f}。</p>"""
    return Template((ROOT / "template.html").read_text("utf-8")).substitute(
        intro="六道自编题，十二次官方调用。两款模型均找准了素数反证中的首处错误，但导学提示和证明细节仍需教师复核。",
        finding="DeepSeek 完成全部六题，五道共同完成题的响应均更快。千问在同余解类题中给出了更完整的中间证明。两款模型各有两份证明图通过结构检查。",
        overview="".join(panel(i, d) for i, d in enumerate(data)),
        tables="".join(chart(rows, i) for i in range(3)),
        buttons=buttons,
        cases="".join(detail(i, c, rows) for i, c in enumerate(CASES)),
        method=method,
        system=escape(SYSTEM),
    )


if __name__ == "__main__":
    path = ROOT.parent / "docs" / "数学证明模型实测.html"
    path.write_text(render(), "utf-8")
    print(path.name)
