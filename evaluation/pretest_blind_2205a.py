"""Generate anonymized comparison packets from already saved replies only."""
import argparse
import json
import secrets
from pathlib import Path

from .pretest_trial_2205a import ROOT, LOCKS, STAGES, DS, QW, messages, fingerprint, require, write_new
from .pretest_blind import inspect


def raw(stage, n, mid, task):
    dest = ROOT / f"{stage}-{n:02}-{mid}.json"
    row = json.loads(dest.read_text("utf8"))
    require((row["case"],row["profile"],row["stage"],row["digest"]) ==
            (n,mid,stage,fingerprint(task)), "错配")
    return row


def key(stage):
    path = LOCKS / (stage + "-blind.json")
    if not path.exists():
        require(any(ROOT.glob(stage+"-*.json")), "无记录")
        write_new(path, {str(n): secrets.choice([DS,QW]) for n in range(1,19)})
    return json.loads(path.read_text("utf8"))


def pair_ids(keys, n):
    m = keys[str(n)]
    return (m, QW if m == DS else DS)


def blind(stage, start, end):
    tasks, keys = messages(stage), key(stage)
    for n in range(start,end+1):
        if not all((ROOT/f"{stage}-{n:02}-{m}.json").exists() for m in (DS,QW)):
            print("已显示到", n-1)
            break
        for mask, mid in zip("AB", pair_ids(keys,n)):
            row = raw(stage,n,mid,tasks[n])
            parsed = inspect(tasks[n],row["answer"])
            badges = {k:v for k,v in parsed.items() if k not in ("suggest","parsed","long") and v}
            print(f"{n:02}{mask}",badges or "",row["status"] if row["status"]!="done" else "")
            for k, parts in parsed["parsed"].items():
                _,a,b,c,q,d=parts
                if len(parsed["parsed"])>1 and a=="正确" and b=="充分" and c=="独立" and k not in parsed["quotes"]:
                    print(k,"✓",d)
                else:
                    print(k,a,b,c,q,d)
            for item in parsed["suggest"]:
                print("→"," ".join(item))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("stage",choices=STAGES)
    p.add_argument("start",type=int)
    p.add_argument("end",type=int)
    opts=p.parse_args()
    blind(opts.stage,opts.start,opts.end)
