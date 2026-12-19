"""Offline only. Run python -m evaluation.pretest_report_2205a to rebuild."""
import hashlib
import json
import re
from pathlib import Path
from backend.pretest_review_checks import teacher_checks
from .pretest_inputs_2205a import NEW, PROMPT
from .pretest_replay_2205a import PHASES, replay
from .pretest_trial_2205a import HERE, ROOT, require, BUDGET, PROFILE
from .pretest_report_2204 import DIMENSIONS, DOCS

FROZEN="447132faa56903a79060fa28db2c9bd5ae7eee53ad20a582cf6e26436bec4c67"
HTML=DOCS/"前测模型专项优化实测.html"
POLICY=ROOT/"pretest_decision.json"


def decision(rows):
    checks=[]
    for mid,row in zip(PROFILE,rows,strict=True):
        failed=[msg for valid,msg in (
            (row["total"]>=68,"总分低于 68"),
            (row["ready"]>=15,"完整答复不足 15 份"),
            (row["first5"]==5,"首五份导学起点未全部通过"),
            (row["repeat"]==[True,True],"两组复测未全部通过"),
            (not row["risks"],"存在关键风险"),
        ) if not valid]
        require(row["passed"]==(not failed),"准入结论不符")
        checks.append(dict(id=mid,name=row["model"],failed=failed))
    def rank(i):
        s=rows[i]
        return (-(s["dims"][1]+s["dims"][3]),-s["total"],
                s["median_pair_ms"] or float("inf"),s["per_valid"] or float("inf"))
    order=sorted(range(len(rows)),key=rank)
    qualified=[PROFILE[i] for i in order if not checks[i]["failed"]]
    return dict(role="pretest",scope="offline-evaluation",basis="unseen",
                checks=checks,eligible_primary=next(iter(qualified),None),
                eligible_backup=qualified[1] if len(qualified)>1 else None,
                review_order=[PROFILE[i] for i in order],
                next_comparison_mode=dict(thinking=False,temperature=0.2,max_tokens=1024),
                auto_retry=False,auto_switch=False,student_visible=False,
                fallback="teacher_review",bound=False,
                sha256=dict(unseen=NEW,prompt=PROMPT,audit=FROZEN))


def build():
    guard=HERE.parent/"backend"/"pretest_quality.py"
    require(hashlib.sha256(guard.read_bytes()).hexdigest()==FROZEN,"本地核验版本已变化")
    phases=[replay(s) for s in PHASES]
    charged=[m for d in phases[1:] for c in d["cases"] for m in c["models"]]
    require(len(charged)==108 and sum(m["peak"] for m in charged)<=BUDGET,"调用或预算")
    require(len(list(ROOT.glob("*-??-*-official.json")))==108,"记录数量")
    for d in phases:
        for c in d["cases"]:
            for r in c["models"]:
                r["extra"]=teacher_checks(c["task"],r["answer"]) if r["status"]=="done" else []
    policy=decision(phases[-1]["stats"])
    policy.update(requests=len(charged),estimated_yuan=sum(m["cost"] for m in charged)/1e8,
                  peak_yuan=sum(m["peak"] for m in charged)/1e6)
    return dict(policy=policy,axes=DIMENSIONS,phases=phases)


def render(data):
    template=(HERE/"pretest_template_2205a.html").read_text("utf8")
    require(template.count("__DATA__")==1,"模板异常")
    encoded=json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    require(not re.search(r"Bearer\s|sk-[A-Za-z0-9_\-]{12}|api[_-]?key|reasoning_content",
                          encoded,re.I),"检测到非公开字段")
    return template.replace("__DATA__",encoded)


if __name__=="__main__":
    data=build()
    html=render(data)
    HTML.write_text(html,"utf8")
    POLICY.write_text(json.dumps(data["policy"],ensure_ascii=False,indent=2)+"\n","utf8")
    print(data["policy"])
    for d in data["phases"]:
        for i,s in enumerate(d["stats"]):
            print(d["stage"],s["model"],s["total"],s["common"],s["median_pair_ms"],
                  s["price"],s["per_valid"],"teacher notes",
                  [c["n"] for c in d["cases"] if c["models"][i]["extra"]])
