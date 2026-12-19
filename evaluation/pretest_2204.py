"""One bounded, isolated 2.2.04 trial. Default command is offline."""
import argparse
import hashlib
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import httpx

from backend import db, models, official

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "docs" / "前测模型同题样本.md"
RESULTS = ROOT / "evaluation" / "pretest_2204_results"
GUARDS = db.DATA / "pretest-2.2.04"
CN = timezone(timedelta(hours=8))
DS, QW = "deepseek-official", "qwen-official"
EXPECTED = {
    DS: ("deepseek", "https://api.deepseek.com", "deepseek-flash"),
    QW: ("qianwenai", "https://maas.qianwenaiapi.com/compatible-mode/v1", "qwen4-max"),
}
# In millionths of a yuan. Never rely on cache hits or the Saturday discount.
RESERVE = {DS: 20_000, QW: 90_000}
BUDGET = 2_000_000
TIMEOUT = 45
FROZEN = "771445e3b377fe00ed5e3da3030b73f781f705f8bcf884a30f02e2f15c91acab"
BATCH = tuple((i, p) for i in range(1, 19)
              for p in ((DS, QW) if i % 2 else (QW, DS)))


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def samples():
    mark = chr(96) * 3
    blocks = re.findall(mark + r"text\n(.*?)\n" + mark, SAMPLES.read_text("utf8"), re.S)
    require(digest("\n".join(blocks)) == FROZEN, "评测文字已改变，停止")
    system, questions, answers, edits, fragments = blocks

    def fields(block):
        return [line.split("｜") for line in block.splitlines()]

    items, original = dict(fields(questions)), dict(fields(answers))
    batch = {}
    for n in range(1, 17):
        rows = {k: ("独立", v) for k, v in original.items()}
        for case, k, v in fields(edits):
            if int(case) == n:
                rows[k] = ("独立", v)
        if 6 <= n <= 15:
            rows = {k: (c, a) for case, k, c, a in fields(fragments) if int(case) == n}
        msg = "\n".join("｜".join([k, items[k], c, a]) for k, (c, a) in rows.items())
        require(len((system + msg).encode()) <= 3349, "输入过长")
        batch[n] = (system, msg)
    require(len(set(batch.values())) == 16 and batch[12][1].endswith("｜缺答｜"), "样本异常")
    require(sum(len(x[1].splitlines()) for x in batch.values()) == 58, "题号异常")
    batch[17], batch[18] = batch[1], batch[5]
    return batch


def load_profiles():
    # Only read existing credentials from the local installation. No init/probe/migrations.
    require(not db.URL and all((db.DATA / f).is_file() for f in
            ("pg.pass", "vault.key", "data/PG_VERSION")), "未找到预期本机环境")
    owned = db.control("status", check=False).returncode != 0
    if owned:
        db.start()
    try:
        profiles = {}
        with db.connect() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            for mid, expected in EXPECTED.items():
                cfg = conn.execute("""
                    SELECT m.id, m.provider, m.endpoint, m.model, m.key_cipher, c.status AS probe
                    FROM models m JOIN model_calls c ON c.id=m.last_probe_id WHERE m.id=%s
                """, (mid,)).fetchone()
                require(cfg and cfg["probe"] == "done", "缺少已验证的配置")
                require((cfg["provider"], cfg["endpoint"], cfg["model"]) == expected,
                        "服务或标识变更")
                official.check_profile(cfg)
                official.check_key(models.cipher().decrypt(cfg["key_cipher"].encode()).decode(), mid)
                profiles[mid] = dict(cfg, thinking=False, max_tokens=1024, temperature=0.2)
        return profiles
    finally:
        if owned:
            # Return our private cold-start cluster to standby unless someone else uses it.
            others = db.one("""SELECT count(*) AS n FROM pg_stat_activity
                WHERE backend_type='client backend' AND pid <> pg_backend_pid()""")
            if not others["n"]:
                db.control("stop", "-m", "smart", "-W", check=False)


def options(cfg):
    mid = cfg["id"]
    opts = official.options(cfg, False)
    expected = ({"thinking": {"type": "disabled"}, "max_tokens": 1024, "temperature": 0.2}
                if mid == DS else
                {"enable_thinking": False, "max_completion_tokens": 1024, "temperature": 0.2})
    require(opts == expected, "推理参数与批准方案不符")
    return opts


def send_once(cfg, pair):
    # The existing direct adapter does one POST with redirects disabled.
    started = time.monotonic()
    result = Queue(maxsize=1)

    def perform():
        metrics = {}
        answer = ""
        try:
            answer, _ = models.remote_chat(cfg, *pair, started + TIMEOUT, metrics=metrics)
            status = "done"
        except httpx.HTTPStatusError as exc:
            status = "http_" + str(exc.response.status_code)
        except (TimeoutError, httpx.TimeoutException):
            status = "timeout"
        except httpx.TransportError:
            status = "network"
        except models.ResponseError:
            status = "incomplete"
        except Exception:
            status = "invalid"
        result.put((status, answer, metrics))

    Thread(target=perform, daemon=True).start()
    try:
        status, answer, metrics = result.get(timeout=TIMEOUT)
    except Empty:
        status, answer, metrics = "timeout", "", {}
    return dict(status=status, answer=answer, metrics=metrics,
                ms=round((time.monotonic() - started) * 1000))


def peak_cost(mid, metrics):
    if not all(type(metrics.get(k)) is int and metrics[k] >= 0 for k in ("input", "output")):
        return RESERVE[mid]
    ri, ro = (2, 8) if mid == DS else (10, 30)
    return ri * metrics["input"] + ro * metrics["output"]


def stop_reason(row, consecutive):
    metrics, mid, status = row["metrics"], row["profile"], row["status"]
    if status in {"http_401", "http_402", "http_403", "http_404", "http_429",
                  "http_400", "http_422", "invalid"} or status.startswith("http_3"):
        return "服务或鉴权异常 " + status
    if metrics.get("returned_model", EXPECTED[mid][2]) != EXPECTED[mid][2]:
        return "模型标识变化"
    if (metrics.get("input", 0) > 4096 or metrics.get("output", 0) > 1024
            or peak_cost(mid, metrics) > RESERVE[mid] or metrics.get("reasoning", 0)):
        return "用量或模式异常"
    if consecutive >= 2:
        return "同一渠道连续两次技术失败"
    return ""


def write_new(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def execute(profiles, root, guards, sender):
    batch = samples()
    for cfg in profiles.values():
        options(cfg)
    root.mkdir(exist_ok=True, parents=True)
    guards.mkdir(exist_ok=True, parents=True)
    spent, failures = 0, {DS: 0, QW: 0}
    for j, (num, mid) in enumerate(BATCH, 1):
        cfg = profiles[mid]
        system, user = batch[num]
        tag = f"{num:02}-{mid}"
        mark, out = guards / (tag + ".lock"), root / (tag + ".json")
        signature = digest(system + "\n" + user)
        if out.exists():
            row = json.loads(out.read_text("utf8"))
            require((row["case"], row["profile"], row["digest"]) == (num, mid, signature),
                    "已存结果不匹配")
        elif mark.exists():
            row = dict(status="unknown", metrics={}, profile=mid)
        else:
            require(spent + RESERVE[mid] <= BUDGET, "已到预算，停止")
            row = dict(case=num, profile=mid, model=cfg["model"], options=options(cfg),
                       digest=signature, started=datetime.now(CN).isoformat(timespec="milliseconds"),
                       timeout=TIMEOUT, order=j)
            write_new(mark, row)
            row.update(sender(cfg, (system, user)))
            row["end"] = datetime.now(CN).isoformat(timespec="milliseconds")
            write_new(out, row)
        spent += peak_cost(mid, row["metrics"])
        failures[mid] = 0 if row["status"] == "done" else failures[mid] + 1
        print(f"{j:02}/36 {row['status']}", flush=True)
        why = stop_reason(row, failures[mid])
        if why:
            print("PAUSED", why, flush=True)
            return False
    return True


@contextmanager
def exclusive():
    # Windows releases this advisory lock even after an interrupted run.
    import msvcrt
    GUARDS.mkdir(exist_ok=True)
    with (GUARDS / "batch.lck").open("a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute-2204", action="store_true")
    args = parser.parse_args()
    sample = samples()
    print("local plan", len(sample), len(BATCH), sum(RESERVE[m] for _, m in BATCH) / 1e6)
    if args.execute_2204:
        with exclusive():
            try:
                loaded = load_profiles()
            except Exception as err:
                print("未发出请求，本机配置检查失败", type(err).__name__)
                raise SystemExit(2) from None
            if not execute(loaded, RESULTS, GUARDS, send_once):
                raise SystemExit(3)
