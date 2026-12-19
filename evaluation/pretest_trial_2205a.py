"""Paid comparison for 2.2.05A only. The default and tests do not load keys."""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import pretest_2204 as base
from .pretest_2204 import CN, DS, QW, EXPECTED, digest, require, write_new, official

HERE = Path(__file__).resolve().parent
ROOT = HERE / "pretest_2205a_results"
LOCKS = base.db.DATA / "pretest-2.2.05A"
STAGES = ("thinking", "revised", "unseen")
BUDGET = 5_000_000  # millionths of a yuan
CAPS = {"thinking": (4096, 4096), "revised": (6144, 1024), "unseen": (6144, 1024)}
PROFILE = (DS, QW)


def messages(stage):
    require(stage in STAGES, "Invalid stage")
    task = base.samples()
    if stage != "thinking":
        from .pretest_inputs_2205a import revised
        task = revised(stage)
    require(list(task) == list(range(1, 19)), "Invalid count/order")
    require(len(set(task.values())) == 16 and task[17] == task[1] and task[18] == task[5],
            "Invalid repeat")
    for num, (system, user) in task.items():
        require(len((system + user).encode()) + 240 <= CAPS[stage][0], "Input size")
        require(len(user.splitlines()) == (1 if 6 <= num <= 15 else 8), "Question count")
        require(all(len(line.split("｜")) == 4 for line in user.splitlines()), "Layout")
        require(not re.search(r"sk-[A-Za-z0-9_\-]{12}|Bearer\s", system + user), "Sensitive input")
    return task


def options(cfg, stage):
    local = dict(cfg, thinking=stage == "thinking", max_tokens=CAPS[stage][1],
                 temperature=0.2, fallback=None)
    mid = cfg["id"]
    require((cfg["provider"], cfg["endpoint"], cfg["model"]) == EXPECTED[mid], "Provider")
    if stage == "thinking":
        spec = ({"thinking": {"type": "enabled"}, "max_tokens": 4096} if mid == DS else
                {"enable_thinking": True, "thinking_budget": 3072,
                 "max_completion_tokens": 4096, "temperature": 0.2})
    else:
        spec = base.options(local)
    require(official.options(local, False) == spec, "Parameter mismatch")
    return local, spec


def fingerprint(pair):
    return digest(pair[0] + "\n" + pair[1])


def reserve(stage, mid):
    a, b = CAPS[stage]
    return base.peak_cost(mid, dict(input=a, output=b))


def bill(row):
    mid = row["profile"]
    m = row["metrics"]
    if not all(type(m.get(k)) is int and m[k] >= 0 for k in ("input", "output")):
        return reserve(row["stage"], mid)
    return base.peak_cost(mid, m)


def hazard(row, consecutive):
    s, mid, mode = row["status"], row["profile"], row["stage"]
    m = row["metrics"]
    if s.startswith(("http_3", "http_4")) or s == "invalid":
        return s
    if m.get("returned_model", EXPECTED[mid][2]) != EXPECTED[mid][2]:
        return "model changed"
    a, b = CAPS[mode]
    if m.get("input", 0) > a or m.get("output", 0) > b or bill(row) > reserve(mode, mid):
        return "cost limit"
    if mode != "thinking" and m.get("reasoning", 0):
        return "thinking mode unexpected"
    if consecutive >= 2:
        return "two consecutive technical errors"
    return ""


def run(stage, profiles, sender, root=ROOT, locks=LOCKS, cap=BUDGET):
    tasks = messages(stage)
    root.mkdir(parents=True, exist_ok=True)
    locks.mkdir(parents=True, exist_ok=True)
    cfg = {mid: options(profiles[mid], stage) for mid in PROFILE}
    spent = 0
    failures = {mid: 0 for mid in PROFILE}
    for prior in STAGES[:STAGES.index(stage)]:
        for n, pair in messages(prior).items():
            for mid in PROFILE:
                file = root / f"{prior}-{n:02}-{mid}.json"
                require(file.is_file(), "Earlier stage incomplete")
                rec = json.loads(file.read_text("utf8"))
                require(rec["digest"] == fingerprint(pair), "Earlier stage mismatch")
                spent += bill(rec)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for n, pair in tasks.items():
            rows, pending = {}, {}
            order = PROFILE if n % 2 else PROFILE[::-1]
            for mid in order:
                tag = f"{stage}-{n:02}-{mid}"
                target = root / (tag + ".json")
                claim = locks / (tag + ".lock")
                if target.exists():
                    rec = json.loads(target.read_text("utf8"))
                    require((rec["profile"], rec["case"], rec["stage"], rec["digest"]) ==
                            (mid, n, stage, fingerprint(pair)), "Result mismatch")
                    rows[mid] = rec
                elif claim.exists():
                    rows[mid] = dict(stage=stage, profile=mid, metrics={}, status="unknown")
                else:
                    pending[mid] = (target, claim)
            need = sum(bill(x) for x in rows.values()) + sum(reserve(stage, m) for m in pending)
            require(spent + need <= cap, "Batch cap")
            futures = {}
            for mid, (target, claim) in pending.items():
                profile, opt = cfg[mid]
                row = dict(stage=stage, case=n, profile=mid, model=profile["model"], options=opt,
                           digest=fingerprint(pair), started=datetime.now(CN).isoformat(timespec="milliseconds"),
                           reserve_micro=reserve(stage, mid), timeout=base.TIMEOUT)
                write_new(claim, row)
                futures[mid] = pool.submit(sender, profile, pair)
                rows[mid] = row
            for mid, future in futures.items():
                row = rows[mid]
                row.update(future.result())
                row["end"] = datetime.now(CN).isoformat(timespec="milliseconds")
                write_new(pending[mid][0], row)
            errors = []
            for mid in PROFILE:
                row = rows[mid]
                spent += bill(row)
                returned = row["status"] == "done" or row["metrics"].get("finish") == "length"
                failures[mid] = 0 if returned else failures[mid]+1
                reason = hazard(row, failures[mid])
                if reason:
                    errors.append(reason)
            print(stage, n, sorted(r["status"] for r in rows.values()), "reserved<=", spent/1e6,
                  flush=True)
            require(not errors, ", ".join(errors))
    return spent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--execute-authorized-2205a", action="store_true")
    args = parser.parse_args()
    stage = args.stage
    inputs = messages(stage)
    print(stage, "pairs", len(inputs), "signature",
          digest("".join(fingerprint(p) for p in inputs.values())), flush=True)
    if not args.execute_authorized_2205a:
        return
    # Confine the advisory lock and wall time to this process, never change role settings.
    base.GUARDS = LOCKS
    base.TIMEOUT = 85 if stage == "thinking" else 45
    with base.exclusive():
        try:
            profiles = base.load_profiles()
        except Exception as exc:
            raise SystemExit("Local credential/profile check failed: " + type(exc).__name__) from None
        run(stage, profiles, base.send_once)


if __name__ == "__main__":
    main()
