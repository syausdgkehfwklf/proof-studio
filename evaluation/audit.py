"""Offline verification only. This module makes no requests and executes no model code."""

import json
import re
from datetime import datetime
from decimal import Decimal
from math import gcd, isqrt
from statistics import median

from .cases import CASES
from .compare import MIDS, RESULTS, fingerprint


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def string(value):
    return isinstance(value, str) and bool(value.strip())


def inspect_graph(case, answer):
    result = {"parsed": False, "fields": False, "edges": False, "source": False}
    try:
        g = json.loads(answer, object_pairs_hook=unique)
    except ValueError:
        return result
    result["parsed"] = True
    if not isinstance(g, dict) or set(g) != {"nodes", "end", "handoff"}:
        return result
    nodes, end, h = g["nodes"], g["end"], g["handoff"]
    if not (
        isinstance(nodes, list)
        and 4 <= len(nodes) <= 14
        and string(end)
        and isinstance(h, dict)
        and set(h) == {"difficulty", "hint", "review"}
        and all(map(string, h.values()))
    ):
        return result
    for n in nodes:
        if not (
            isinstance(n, dict)
            and set(n) == {"id", "claim", "why", "deps", "origin", "ref", "status"}
            and all(string(n[k]) for k in ("id", "claim", "why"))
            and n["status"] == "待核验"
            and n["origin"] in ("原文", "补全", "自主")
            and (string(n["ref"]) if n["origin"] == "原文" else n["ref"] is None)
            and isinstance(n["deps"], list)
            and all(map(string, n["deps"]))
        ):
            return result
    result.update(fields=True, nodes=len(nodes))
    original = re.findall(r"^([AD]\d) (.+)$", case.prompt, re.MULTILINE)
    quoted = [(n["ref"], n["claim"]) for n in nodes if n["origin"] == "原文"]
    result["source"] = bool(original) and sorted(original) == sorted(quoted)
    ancestry = {}
    for n in nodes:
        deps = n["deps"]
        if (
            n["id"] in ancestry
            or len(set(deps)) != len(deps)
            or any(d not in ancestry for d in deps)
        ):
            return result
        ancestry[n["id"]] = {n["id"]}.union(*(ancestry[d] for d in deps))
    result["edges"] = nodes[-1]["id"] == end and len(ancestry[end]) == len(nodes)
    return result


def estimate(row):
    """2026-12-16 public list prices in RMB per million tokens, not a bill."""
    usage = row["metrics"]
    if not {"input", "cached", "output"}.issubset(usage):
        return None
    if row["profile"] == MIDS[0]:
        normal, hit, output = 10, Decimal("0.5"), 30
    else:
        # All samples fall outside both weekday peak periods, Beijing time.
        at = datetime.fromisoformat(row["started"])
        if at.strftime("%z") != "+0800" or 9 <= at.hour < 12 or 14 <= at.hour < 18:
            raise ValueError("Recheck the applicable DeepSeek tariff")
        normal, hit, output = 1, Decimal("0.02"), 4
    return (
        (usage["input"] - usage["cached"]) * normal
        + usage["cached"] * hit
        + usage["output"] * output
    ) / Decimal(1_000_000)


def load_rows():
    rows = []
    for case in CASES:
        for mid in MIDS:
            data = json.loads((RESULTS / f"{case.id}-{mid}.json").read_text("utf-8"))
            assert (data["case"], data["profile"], data["prompt_sha256"]) == (
                case.id,
                mid,
                fingerprint(case),
            )
            opt = data["options"]
            if mid == MIDS[0]:
                assert opt["enable_thinking"] and opt["max_completion_tokens"] == 8192
            else:
                assert (
                    opt["thinking"]["type"] == "enabled" and opt["max_tokens"] == 8192
                )
            usage = data["metrics"]
            if data["status"] == "done":
                assert data["answer"].strip() and usage["finish"] == "stop"
                assert usage["total"] == usage["input"] + usage["output"]
                assert (
                    0 <= usage["cached"] <= usage["input"] and usage["output"] <= 8192
                )
            data["cost"] = estimate(data)
            if case.id in ("02", "06"):
                data["graph"] = inspect_graph(case, data.get("answer", ""))
            rows.append(data)
    return rows


def summary(rows, mid):
    group = [r for r in rows if r["profile"] == mid]
    elapsed = sorted(r["ms"] for r in group if r["status"] == "done")
    usage = {
        k: sum(r["metrics"].get(k, 0) for r in group)
        for k in ("input", "cached", "output", "reasoning", "total")
    }
    return dict(
        count=len(elapsed),
        median=median(elapsed) if elapsed else None,
        slowest=max(elapsed, default=None),
        timeouts=sum(r["status"] == "timeout" for r in group),
        cost=sum(r["cost"] for r in group)
        if all(r["cost"] is not None for r in group)
        else None,
        **usage,
    )


def math_checks():
    """Supplementary finite checks, independent of the models' text."""
    counts = [0, 0, 0]
    for a in range(2, 21):
        for m in range(1, 16):
            for n in range(1, 31):
                assert ((a**n + 1) % (a**m + 1) == 0) == (
                    n % m == 0 and n // m % 2 == 1
                )
                counts[0] += 1
    for m in range(2, 31):
        for a in range(-30, 31):
            d = gcd(a, m)
            for b in range(-30, 31):
                if b % d:
                    continue
                xs = {x for x in range(m) if (a * x - b) % m == 0}
                assert len(xs) == d
                assert xs == {
                    x for x in range(m) if ((a // d) * x - b // d) % (m // d) == 0
                }
                counts[1] += 1
    product = 1
    trial = {}
    for p in (2, 3, 5, 7, 11, 13):
        product *= p
        v = product + 1
        trial[v] = next((t for t in range(2, isqrt(v) + 1) if v % t == 0), None)
    assert trial == {3: None, 7: None, 31: None, 211: None, 2311: None, 30031: 59}
    assert 30031 == 59 * 509
    assert [211 % p for p in (2, 3, 5, 7, 11, 13)] == [1, 1, 1, 1, 2, 3]
    assert [509 % p for p in (2, 3, 5, 7, 11, 13, 17, 19)] == [1, 2, 4, 5, 3, 2, 16, 15]
    for product_value, q in ((6, 7), (14, 3)):
        assert (product_value + 1) % q == 0 and product_value % q != 0
    for p in (3, 5, 7, 11, 13):
        for e in range(2, 5):
            m = p**e
            assert [x for x in range(m) if x * x % m == 1] == [1, m - 1]
            counts[2] += m
    assert 3**2 % 8 == 1 and 3 % 8 not in (1, 7)
    return (
        counts,
        trial,
        {
            p: 2311 % p
            for p in range(2, 49)
            if all(p % i for i in range(2, isqrt(p) + 1))
        },
    )


if __name__ == "__main__":
    print("finite checks", math_checks())
    records = load_rows()
    for r in records:
        print(
            r["case"], r["model"], r["status"], r["ms"], r["cost"], r.get("graph", "")
        )
    for profile in MIDS:
        print(profile, summary(records, profile))
