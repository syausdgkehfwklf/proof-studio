"""Authorized 2.1.04 run. With no arguments this only prints the local plan."""

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from backend import db, models, official

from .cases import CASES, SYSTEM

MIDS = ("qwen-official", "deepseek-official")
LIMIT = 8192
ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
GUARDS = db.DATA / "compare-2.1.04"
CHINA = timezone(timedelta(hours=8))


def fingerprint(case):
    return hashlib.sha256((SYSTEM + "\n" + case.prompt).encode()).hexdigest()


def settings(mids=MIDS):
    db.start()
    picked = {}
    for mid in mids:
        m = db.one(
            """SELECT m.*, c.status AS probe FROM models m
            JOIN model_calls c ON c.id=m.last_probe_id WHERE m.id=%s""",
            (mid,),
        )
        if not m or m["probe"] != "done":
            raise SystemExit(f"{mid} 未验证，未发送评测")
        official.check_profile(m)
        official.check_key(
            models.cipher().decrypt(m["key_cipher"].encode()).decode(), mid
        )
        picked[mid] = m | {"thinking": True, "max_tokens": LIMIT, "fallback": None}
    return picked


def run_one(case, config, results, guards):
    mid = config["id"]
    slug = case.id + "-" + mid
    output = results / (slug + ".json")
    claim = guards / (slug + ".lock")
    if output.exists():
        return slug + " already recorded"
    try:
        # An interrupted/ambiguous send must not become a second paid attempt.
        with claim.open("x", encoding="utf-8") as f:
            f.write(fingerprint(case))
    except FileExistsError:
        return slug + " already claimed"
    metrics = {}
    row = {
        "case": case.id,
        "profile": mid,
        "model": config["model"],
        "options": official.options(config, False),
        "prompt_sha256": fingerprint(case),
        "started": datetime.now(CHINA).isoformat(timespec="milliseconds"),
        "timeout_s": official.TIMEOUT,
        "metrics": metrics,
    }
    t0 = time.monotonic()
    try:
        # One direct request. No task dispatcher, history, retrieval, retry, or fallback.
        answer, _ = models.remote_chat(
            config,
            SYSTEM,
            case.prompt,
            t0 + official.TIMEOUT,
            metrics=metrics,
        )
        row.update(status="done", answer=answer)
    except httpx.HTTPStatusError as exc:
        row["status"] = f"http_{exc.response.status_code}"
    except (httpx.TimeoutException, TimeoutError):
        row["status"] = "timeout"
    except httpx.TransportError:
        row["status"] = "network"
    except models.ResponseError:
        row["status"] = "incomplete"
    except (ValueError, KeyError, IndexError, AttributeError, TypeError):
        row["status"] = "invalid_response"
    row["ms"] = round((time.monotonic() - t0) * 1000)
    with output.open("x", encoding="utf-8") as f:
        json.dump(row, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return f"{slug} {row['status']} {row['ms']} ms {metrics.get('total', '?')} tokens"


def execute():
    if tuple(case.id for case in CASES) != ("01", "02", "03", "04", "05", "06"):
        raise SystemExit("评测范围改变")
    if all((RESULTS / f"{c.id}-{mid}.json").exists() for c in CASES for mid in MIDS):
        print("12 results already recorded. No new requests.")
        return
    configs = settings()
    RESULTS.mkdir(exist_ok=True)
    GUARDS.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, case in enumerate(CASES):
            ids = MIDS if i % 2 == 0 else MIDS[::-1]
            jobs = [
                pool.submit(run_one, case, configs[mid], RESULTS, GUARDS) for mid in ids
            ]
            for job in jobs:
                print(job.result(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--run-2104", action="store_true", help="执行本轮尚未发送的评测，可能计费"
    )
    if parser.parse_args().run_2104:
        execute()
    else:
        print("PREVIEW ONLY", MIDS, LIMIT, "tokens per response")
        for c in CASES:
            print(c.id, c.skill, fingerprint(c)[:12], *c.checks, sep=" | ")
