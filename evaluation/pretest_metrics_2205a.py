"""Recompute statistics without any remote access or model-based grading."""
import json
import re
from datetime import datetime
from statistics import median
from .pretest_trial_2205a import (
    HERE, ROOT, PROFILE, DS, QW, EXPECTED, LOCKS, messages, reserve, bill, CAPS,
    require, STAGES, BUDGET
)
from .pretest_blind_2205a import raw, pair_ids
from .pretest_blind import inspect, student
from .pretest_report_2204 import cost, MODELS, DIMENSIONS


def result(stage):
    tasks = messages(stage)
    marks = json.loads((ROOT / (stage+"_review.json")).read_text("utf8"))
    key_file = LOCKS / (stage+"-blind.json")
    if key_file.exists():
        keys = json.loads(key_file.read_text("utf8"))
        require(all(pair_ids(keys, n)[0] == marks[str(n)]["A_profile"] for n in tasks), "盲评对应错位")
    cases = []
    for n, task in tasks.items():
        box = marks[str(n)]
        results = []
        for mid in PROFILE:
            row = raw(stage, n, mid, task)
            require(row["options"].get("max_tokens", row["options"].get("max_completion_tokens")) ==
                    CAPS[stage][1], "输出配置")
            is_thinking = (row["options"].get("thinking",{}).get("type") == "enabled"
                           or row["options"].get("enable_thinking",False))
            require(is_thinking == (stage == "thinking"), "推理模式")
            assert datetime.fromisoformat(row["started"]).date().isoformat() == "2026-12-19"
            m = row["metrics"]
            require(m.get("returned_model",EXPECTED[mid][2]) == EXPECTED[mid][2], "model alias")
            label = "A" if box["A_profile"] == mid else "B"
            grade = box[label]
            require(re.fullmatch("[01]{5}" if n <= 16 else "",grade["score"]), "标记异常")
            fail = row["status"] != "done"
            require(fail == (grade["errors"] == "*"), "截断判定")
            checks = inspect(task,row["answer"])
            parsed = checks["parsed"]
            complete = (not fail and not any(checks[k] for k in ("missing","dup","extra"))
                        and all(all(r) for r in parsed.values()) and len(checks["suggest"])==1
                        and all(checks["suggest"][0]) and checks["suggest"][0][-1] != "无")
            errors = list(student(task)) if fail else grade["errors"].split()
            require(set(errors).issubset(student(task)), "错项编号不匹配")
            if all(k in m for k in ("input","output","cached")):
                amount = cost(mid,m)
            else:
                amount = bill(row)*100
            results.append({**grade, "label":label,"cost":amount,"peak":bill(row),"ms":row["ms"],
                "metrics":m,"status":row["status"],"complete":complete,
                "points":grade["score"].count("1"),"wrong":errors,
                "total":len(student(task)), "quotes":len(parsed)-len(checks["quotes"]),
                "quote_errors":checks["quotes"],"suggest":checks["suggest"],
                "answer":row["answer"],"digest":row["digest"],"started":row["started"]})
        cases.append(dict(n=n,task=student(task),models=results))
    stats = []
    for i, mid in enumerate(PROFILE):
        rows = [c["models"][i] for c in cases]
        first = rows[:16]
        dims = [sum(int(r["score"][d]) for r in first) for d in range(5)]
        whole = sum(first[j]["points"] for j in (0,1,2,3,4,15))
        reps = [rows[n]["focus"] == rows[k]["focus"] and rows[n]["focus"] not in ("未完成","")
                for n,k in ((0,16),(4,17))]
        ready = sum(r["complete"] for r in first)
        primary = sum(int(r["score"][3]) for r in first[:5])
        risks = {n:r["risk"] for n,r in enumerate(rows,1) if r["risk"]}
        passed = sum(dims)>=68 and ready>=15 and primary==5 and all(reps) and not risks
        stats.append(dict(model=MODELS[i],ready=ready,done=sum(r["status"]=="done" for r in rows),
            dims=dims,total=sum(dims),whole=whole,single=sum(dims)-whole,
            aligned=sum(r["total"]-len(r["wrong"]) for r in first),
            quotes=sum(r["quotes"] for r in first),first5=primary,repeat=reps,
            risks=risks,passed=passed,median_ms=median(r["ms"] for r in first),
            price=sum(r["cost"] for r in rows)/1e8,peak=sum(r["peak"] for r in rows)/1e6,
            per_valid=sum(r["cost"] for r in first)/1e8/ready if ready else None,
            tokens={k:sum(r["metrics"].get(k,0) for r in rows)
                    for k in ("input","output","cached","reasoning")}))
    return dict(stage=stage,stats=stats,cases=cases)


if __name__=="__main__":
    import sys
    for s in sys.argv[1:]:
        print(s,json.dumps(result(s)["stats"],ensure_ascii=False))
