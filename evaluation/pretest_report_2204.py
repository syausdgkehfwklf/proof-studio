"""Rebuild the local 2.2.04 report from the saved answers and blind judgements. No API."""
import json
import re
from datetime import datetime
from pathlib import Path
from statistics import median

from .pretest_2204 import BATCH, DS, QW, EXPECTED, RESULTS, ROOT, peak_cost, require, samples
from .pretest_blind import KEY, assignments, inspect, read_row, student

DOCS = ROOT / "docs"
HERE = Path(__file__).resolve().parent
MODELS = ("DeepSeek V4.1 Flash", "千问 Qwen4-Max")
DIMENSIONS = ("数学与结论", "理由与归因", "证据与独立性", "导学起点", "交接与首问")
TITLES = (
    "商不同，还能提取公因子吗", "全部获奖与部分入选", "乘积中的一个因子",
    "充分依据与自主尝试", "只写了“一定”", "符号与等式冲突",
    "结论对，理由错", "无法确定与一定没有", "因子与素因子",
    "用一个数例推断所有合数", "一个正例能说明一般情况吗", "空白答卷",
    "提示后答对", "算术错误与以例代证", "用 8.5 颗棋子说明矛盾",
    "两道题，同一个负倍数误解", "复测 01 · 误解取差条件", "复测 05 · 只给结论",
)


def cost(mid, m):
    # 2026-12-19 is a Saturday in China. Return integer hundredths of a microyuan.
    ri, rc, ro = (100, 2, 400) if mid == DS else (1000, 50, 3000)
    return (m["input"] - m["cached"]) * ri + m["cached"] * rc + m["output"] * ro


def rubric():
    plan = (DOCS / "前测模型选型与对比方案.md").read_text("utf8")
    return [line.split("|")[2:4] for line in plan.splitlines()
            if re.match(r"^\| [01][0-9](?: · .|、| \|)", line)]


def analyze():
    tasks = samples()
    marks = json.loads((HERE / "pretest_2204_review.json").read_text("utf8"))
    if KEY.is_file():
        require(all(marks[str(n)]["A_profile"] == order[0] for n, order in
                    assignments().items()), "匿名评阅顺序错配")
    criteria = rubric()
    require(len(criteria) == 17, "判据不齐")
    cases, allrows = [], []
    require(len(list(RESULTS.glob("*.json"))) == 36, "实测条目不全")
    for n, pair in tasks.items():
        box = marks[str(n)]
        record = dict(n=n, title=TITLES[n - 1], reference=criteria[min(n, 17) - 1],
                      source=student(pair), models=[])
        for mid in (DS, QW):
            row = read_row(n, mid, pair)
            label = "A" if box["A_profile"] == mid else "B"
            review = box[label]
            m = row["metrics"]
            require(row["status"] == "done" and m["finish"] == "stop", "未正常返回")
            require(m["returned_model"] == EXPECTED[mid][2] and
                    not m.get("reasoning") and row["options"]["temperature"] == 0.2,
                    "模型参数异常")
            require((mid == DS and row["options"]["thinking"]["type"] == "disabled"
                     and row["options"]["max_tokens"] == 1024)
                    or (mid == QW and row["options"]["enable_thinking"] is False and
                        row["options"]["max_completion_tokens"] == 1024), "推理模式异常")
            require(0 <= m["cached"] <= m["input"] <= 4096 and m["output"] <= 1024
                    and m["input"] + m["output"] == m["total"], "用量异常")
            require(datetime.fromisoformat(row["started"]).date().isoformat() == "2026-12-19",
                    "需重新核对费率")
            checks = inspect(pair, row["answer"])
            require(not any(checks[k] for k in ("missing", "extra", "dup", "condition"))
                    and len(checks["suggest"]) == 1, "字段检查失败")
            wrong = review["wrong"]
            require(set(wrong).issubset(checks["parsed"]) and
                    re.fullmatch("[01]{5}" if n <= 16 else "", review["marks"]), "复核记录异常")
            complete = all(all(values) for values in checks["parsed"].values()) and (
                checks["suggest"][0][-1] not in ("", "无"))
            require(complete == review["complete"], "完整性标记不一致")
            length_ok = sum(len(re.sub(r"\s", "", r[4])) <= 12 and k not in checks["quotes"]
                            for k, r in checks["parsed"].items())
            allrows.append(row)
            record["models"].append(dict(
                **review, ms=row["ms"], usage=m, order=row["order"], started=row["started"],
                answer=row["answer"], quotes=checks["quotes"], long=checks["long"],
                suggestion=checks["suggest"][0], amount=cost(mid, m),
                verified=len(checks["parsed"]) - len(checks["quotes"]),
                short=length_ok, aligned=len(checks["parsed"]) - len(wrong),
                score=review["marks"].count("1"), label=label))
        cases.append(record)
    seq = sorted(allrows, key=lambda r: r["order"])
    require(tuple((r["case"], r["profile"]) for r in seq) == BATCH, "配对次序异常")
    require(all(a["end"] <= b["started"] for a, b in zip(seq, seq[1:])), "非串行")
    limit = sum(peak_cost(r["profile"], r["metrics"]) for r in seq)
    require(limit <= 2_000_000, "费用异常")
    pairs = [case["models"] for case in cases[:16] if all(x["complete"] for x in case["models"])]
    stats = []
    for i in (0, 1):
        rows = [c["models"][i] for c in cases]
        first = rows[:16]
        usable = [r for r in first if r["complete"]]
        durations = [r["ms"] for r in usable]
        cost16 = sum(r["amount"] for r in first)
        byaxis = [sum(int(r["marks"][k]) for r in first) for k in range(5)]
        whole = sum(first[k]["score"] for k in (0, 1, 2, 3, 4, 15))
        repeat = [rows[k]["focus"] == rows[j]["focus"] for k, j in [(0, 16), (4, 17)]]
        stats.append(dict(name=MODELS[i], dims=byaxis, total=sum(byaxis), whole=whole,
            single=sum(byaxis) - whole, valid=len(usable), match=sum(repeat), repeat=repeat,
            first5=sum(int(r["marks"][3]) for r in first[:5]),
            valid18=sum(r["complete"] for r in rows),
            med=median(durations), med16=median(r["ms"] for r in first),
            med18=median(r["ms"] for r in rows),
            medpair=median(p[i]["ms"] for p in pairs), slow=max(durations),
            slowid=1+next(k for k,r in enumerate(first) if r["ms"] == max(durations)),
            slow18=max(r["ms"] for r in rows),
            within=[sum(r["complete"] and r["ms"] <= sec * 1000 for r in rows)
                    for sec in (10, 30)],
            amount=sum(r["amount"] for r in rows), amount16=cost16, per=cost16/len(usable),
            **{k: sum(r[k] for r in first) for k in ("aligned", "verified", "short")},
            **{k: sum(r["usage"][k] for r in rows) for k in ("input", "cached", "output")}))
    return dict(cases=cases, stats=stats, count=len(pairs), start=seq[0]["started"],
                end=seq[-1]["end"], peak=limit, axes=DIMENSIONS,
                diff=median(p[1]["ms"] - p[0]["ms"] for p in pairs),
                faster=sum(p[0]["ms"] < p[1]["ms"] for p in pairs))


def write_html(data):
    page = (HERE / "pretest_template_2204.html").read_text("utf8")
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    require(page.count("__DATA__") == 1, "报告模板异常")
    (DOCS / "前测诊断模型实测.html").write_text(page.replace("__DATA__", payload), encoding="utf8")


if __name__ == "__main__":
    result = analyze()
    write_html(result)
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, ensure_ascii=False))
