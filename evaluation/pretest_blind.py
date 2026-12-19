"""Read only finalized outputs in a randomized, anonymous order for each case."""
import argparse
import json
import re
import secrets
from pathlib import Path

from .pretest_2204 import DS, QW, RESULTS, GUARDS, digest, samples, require, write_new

KEY = GUARDS / "blind-index.json"
HERE = Path(__file__).resolve().parent


def assignments():
    if not KEY.is_file():
        write_new(KEY, {str(n): secrets.randbelow(2) for n in range(1, 19)})
    return {int(n): ((DS, QW) if k else (QW, DS))
            for n, k in json.loads(KEY.read_text("utf8")).items()}


def read_row(n, mid, task):
    path = RESULTS / f"{n:02}-{mid}.json"
    if not path.is_file():
        return None
    row = json.loads(path.read_text("utf8"))
    require(row["digest"] == digest(task[0] + "\n" + task[1]) and
            row["profile"] == mid and row["case"] == n, "输入未匹配")
    return row


def student(task):
    return {x[0]: x[1:] for x in (line.split("｜") for line in task[1].split("\n"))}


def norm(s):
    # Ignore visual spacing, enclosing quotation marks and glyph variants of minus.
    return re.sub(r"\s", "", s.strip('“”"「」')).replace("−", "-")


def inspect(task, answer):
    expected = student(task)
    result = {"missing": list(expected), "dup": [], "extra": [], "long": [],
              "quotes": [], "condition": [], "suggest": [], "parsed": {}}
    for line in answer.splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.strip().split("｜")]
        if parts[0] == "建议" and len(parts) == 4:
            result["suggest"].append(parts[1:])
            continue
        if len(parts) != 6 or parts[0] not in expected:
            result["extra"].append(line)
            continue
        k, decision, reason, status, quote, why = parts
        if k in result["parsed"]:
            result["dup"].append(k)
            continue
        result["missing"].remove(k)
        _, actual, source = expected[k]
        if status != actual:
            result["condition"].append(k)
        if len(norm(quote)) > 12 or len(norm(why)) > 30:
            result["long"].append(k)
        if not norm(quote) or norm(quote) not in norm(source or "空白"):
            result["quotes"].append(k)
        result["parsed"][k] = parts
    return result


def blind(begin, end):
    tasks, mapping = samples(), assignments()
    for n in range(begin, end + 1):
        rows = [read_row(n, mid, tasks[n]) for mid in mapping[n]]
        if None in rows:
            print("未齐", n)
            continue
        for label, row in zip("AB", rows):
            checks = inspect(tasks[n], row["answer"])
            print(f"\n{n:02}{label}", {k: v if k != "extra" else len(v) for k, v in
                checks.items() if k not in ("parsed", "suggest") and v})
            print(row["answer"] or "[无可判读正文]")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("begin", type=int)
    p.add_argument("end", type=int)
    a = p.parse_args()
    blind(a.begin, a.end)
