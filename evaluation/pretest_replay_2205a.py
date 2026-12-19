"""Replay on fixed local inputs. Scores never enter the audit function."""
import re
from statistics import median
from backend.pretest_quality import audit
from .pretest_report_2204 import analyze, rubric, MODELS, TITLES
from .pretest_metrics_2205a import result, HERE, STAGES, require

PHASES=("original",*STAGES)
TITLES_NEW=("商必须相同吗","另外两个因子的条件","总目录和看板","八项充分依据","只说肯定是",
            "单个正例","5 和 9 的素性","提示后的重述","能否排除展品","整除与乘法方向",
            "乘积计算与一般性","奇数的说法","从 21 推及所有合数","没有作答","每袋 6.75 枚",
            "负倍数与两处错误","复测 01 · 提取因子","复测 05 · 只给结论")


def original():
    old=analyze()
    stats=[]
    for s in old["stats"]:
        stats.append(dict(model=s["name"],ready=s["valid"],done=18,
            quotes=s["verified"],median_ms=s["med16"],price=s["amount"]/1e8,
            per_valid=s["per"]/1e8, passed=False,
            **{k:s[k] for k in ("dims","total","whole","single","aligned","first5","repeat")}))
    cases=[]
    for c in old["cases"]:
        models=[dict(score=m["marks"], points=m["score"], status="done", cost=m["amount"],
                     **{k:m[k] for k in ("answer","complete","note","ms","label","wrong")})
                for m in c["models"]]
        cases.append(dict(n=c["n"],task=c["source"],models=models))
    return dict(stage="original",stats=stats,cases=cases)


def review_counts(rows):
    # Flag a draft which scored < 5, a bad mandatory field or a critical risk as needing review.
    counts=dict(hit=0, miss=0, false_block=0, clean=0, uncertain_bad=0, uncertain_good=0)
    for r in rows:
        bad=r["points"]<5 or not r["complete"] or bool(r.get("risk"))
        key={"暂停":("false_block","hit"),"存疑":("uncertain_good","uncertain_bad"),
             "待审草稿":("clean","miss")}[r["audit"]["state"]][int(bad)]
        counts[key]+=1
        r["classification"]=key
    counts["needs"]=len(rows)-counts["clean"]-counts["miss"]
    counts["format"]=sum(bool(r["audit"]["format"]) for r in rows)
    return counts


def replay(stage):
    d=original() if stage=="original" else result(stage)
    titles, refs=TITLES, rubric()
    if stage=="unseen":
        text=(HERE.parent/"docs"/"前测专项验收判据.md").read_text("utf8")
        titles,refs=TITLES_NEW,[ln.split("|")[2:4] for ln in text.splitlines()
            if re.match(r"^\| [01][0-9](?:、| \|)",ln)]
    require(len(refs)==17,"判据缺失")
    for c in d["cases"]:
        c["title"]=titles[c["n"]-1]
        c["reference"]=refs[min(17,c["n"])-1]
        for m in c["models"]:
            m["audit"]=audit(c["task"],m["answer"],returned=m["status"]=="done")
    pairs=[c["models"] for c in d["cases"][:16] if all(m["complete"] for m in c["models"])]
    for i,s in enumerate(d["stats"]):
        s["common"]=len(pairs)
        s["median_pair_ms"]=median(p[i]["ms"] for p in pairs) if pairs else None
        s["review"]=review_counts([c["models"][i] for c in d["cases"][:16]])
    return d


if __name__=="__main__":
    import sys
    for stage in sys.argv[1:] or PHASES:
        data=replay(stage)
        for i,stats in enumerate(data["stats"]):
            print(stage,MODELS[i],stats["review"])
            for c in data["cases"][:16]:
                m=c["models"][i]
                if m["classification"] in ("miss","false_block","uncertain_good"):
                    print(c["n"],m["classification"], m["note"],m["audit"]["blocked"],m["audit"]["review"])
