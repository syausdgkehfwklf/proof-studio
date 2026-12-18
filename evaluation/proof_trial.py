"""2.1.14. Each approved trial has its own inputs, immutable limit and archive."""

import argparse
import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from psycopg import sql

from backend import collaboration, db, models, official
from backend.course_store import Edition, Entry, Page, fingerprint, import_edition
from backend.proof import providers, store
from backend.proof.contracts import (
    AGENT,
    BACKUP,
    PRIMARY,
    Binding,
    Packet,
    Work,
    decode,
)

from .compare import CHINA, settings

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "proof_results"
GUARDS = db.DATA / "proof-2.1.14"
RETEST_RESULTS = ROOT / "proof_results_v2"
RETEST_GUARDS = db.DATA / "proof-2.1.14-v2"
RETEST = tuple((c, PRIMARY) for c in ("W1", "W2", "W3", "W4"))
V2_SYSTEM = "3bab061abedef6d52c70aee7a53c369c9dda471a6e8d0e7663782289b899db71"
W4_RESULTS = ROOT / "proof_results_v3"
W4_GUARDS = db.DATA / "proof-2.1.14-v3"
W4_PAYLOAD = "93158f5a4f1d82081dbc17d2252c871ab560d8e6092e647f3d9e1979d869a672"
V4_RESULTS = ROOT / "proof_results_v4"
V4_GUARDS = db.DATA / "proof-2.1.14-v4"
V4_PAYLOAD = "d178ad72280ea218395cb7bf0199fdf0d48500cab7bb25f29a2eb63a773d2030"
EXAMPLES = json.loads((db.ROOT / "docs/math-proof/examples.json").read_text("utf8"))
SCHEDULE = (
    ("W1", PRIMARY),
    ("W2", PRIMARY),
    ("W2", BACKUP),
    ("W3", PRIMARY),
    ("W4", PRIMARY),
)
PACKETS = {
    "W1": "9c0e8a7df6421cc9e00d06f19c0239ac275970b4de08d1e2a4edc8c8baf8a9b7",
    "W2": "793d7da33ad60fceaef21d27534663207ca17d05eecd8dd4c6fa5c6f7571e977",
    "W3": "523b5b5cfbbf963abb23aed388c99dea719790010c040b91f14c7ccdb8b997d3",
    "W4": "8c0881bbc9feab8b1281434c20ea906cc82a48784a70026df21bdb17f306c621",
}
ACCESS = store.Access("trial-reviewer", "trial-math", "review", "review")
TOPIC = "整除推理演练"
PROMPT_V1 = (
    "1d786dc6d91a00e7828ca38f75bf5285e3cb8abab5ff7a33bd6d212d927c225b",
    "3abc097d1bb34a124aae8c98621877e1d2fe6965b1d9a9ec8dadf740944daa56",
)


def material(case):
    data = EXAMPLES[case + "_packet"]
    if fingerprint(data) != PACKETS[case]:
        raise ValueError("自编题内容已变更")
    return Packet.model_validate(data)


class Batch(NamedTuple):
    schedule: tuple[tuple[str, str], ...]
    results: Path
    guards: Path
    edition: int
    payload: str | None = None

    @property
    def prompt(self):
        return f"proof-prompt/{self.edition}"


def series(v2=False, v3=False, v4=False):
    if sum(map(bool, (v2, v3, v4))) > 1:
        raise ValueError("一次只能执行一轮评测")
    if v4:
        return Batch((("W4", PRIMARY),), V4_RESULTS, V4_GUARDS, 4, V4_PAYLOAD)
    if v3:
        return Batch((("W4", PRIMARY),), W4_RESULTS, W4_GUARDS, 3, W4_PAYLOAD)
    if v2:
        return Batch(RETEST, RETEST_RESULTS, RETEST_GUARDS, 2)
    return Batch(SCHEDULE, RESULTS, GUARDS, 1)


def check_payload(case, mid, system, body, **rounds):
    batch = series(**rounds)
    if (case, mid) not in batch.schedule:
        raise ValueError("请求超出授权")
    digest = db.fingerprint(system + "\n" + body)
    if batch.payload is not None:
        if (
            digest != batch.payload
            or system != providers.prompts(batch.prompt)[0]
            or body != material("W4").model_dump_json()
        ):
            raise ValueError("提示词或 W4 原题与本轮授权不符")
        return digest
    parts = providers.original_prompts()
    expected = "\n\n".join(parts) if mid == BACKUP else parts[0]
    if batch.edition == 2:
        expected = parts[0] + "\n\n" + providers.output_rules()
        if db.fingerprint(expected) != V2_SYSTEM:
            raise ValueError("第二版提示词已变更")
    if (
        tuple(db.fingerprint(t) for t in parts) != PROMPT_V1
        or system != expected
        or decode(body) != material(case).model_dump()
    ):
        raise ValueError("模型材料与授权不一致")
    return digest


def claim(case, mid, digest, **rounds):
    batch = series(**rounds)
    if (case, mid) not in batch.schedule or (
        batch.payload is not None and digest != batch.payload
    ):
        raise ValueError("请求超出授权")
    if batch.payload is not None and (batch.results / f"{case}-{mid}.json").exists():
        raise FileExistsError("已存在本轮 W4 记录")
    batch.guards.mkdir(exist_ok=True)
    with (batch.guards / f"{case}-{mid}.lock").open("x", encoding="ascii") as f:
        f.write(digest)
        f.flush()
        os.fsync(f.fileno())


@contextmanager
def sandbox():
    """Standalone CLI only. No credentials or course records copied into the test schema."""
    if db.URL:
        raise SystemExit("评测仅支持本机数据库")
    previous = db.SCHEMA
    schema = "proof_trial_" + uuid.uuid4().hex
    started_here = db.control("status", check=False).returncode != 0
    db.start()
    try:
        db.SCHEMA = schema
        db.init()
        with db.connect() as con:
            official.provision(con)
            con.execute(
                "UPDATE models SET key_cipher='memory-only' WHERE id=ANY(%s)",
                ([PRIMARY, BACKUP],),
            )
            con.execute(
                """INSERT INTO agents(id,name,prompt,model_id,capability)
                        VALUES(%s,'临时占位','不参与生成',%s,'隔离实测')""",
                (AGENT, PRIMARY),
            )
            con.execute(
                "INSERT INTO courses(id,title) VALUES(%s,%s)", (ACCESS.course, TOPIC)
            )
        raw = "本地核对用。非零整数 a 整除 b，指存在整数 k 使 b=ak。"
        page = Page(1, "演练", raw)
        entry = Entry(
            "rule",
            TOPIC,
            "定义",
            "整除定义",
            raw,
            (page.fragment("定义", 0, len(raw)),),
        )
        result = import_edition(
            Edition(
                ACCESS.course,
                "trial",
                "自编演练",
                db.fingerprint(raw),
                {"type": "教师原始内容"},
                (page,),
                (entry,),
            )
        )
        yield result["version"]
    finally:
        db.SCHEMA = previous
        with db.connect() as con:
            con.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(schema)
                )
            )
        if started_here:
            db.control("stop", "-m", "smart", "-w", "-t", "8", check=False)


def issue(version, case, mid, *, retest=False):
    supplement = mid == BACKUP
    b = Binding(
        v="proof/1",
        kind="binding",
        request_id=uuid.uuid4().hex,
        task_id=uuid.uuid4().hex,
        matter_id="matter-" + case,
        course=ACCESS.course,
        material="trial",
        version=version,
        revision=1,
        topic=TOPIC,
        purpose="supplement" if supplement else "analyze",
        audience="review",
        stage="review",
        node="rule",
        level=None,
        providers=[mid],
    )
    work = Work(
        packet=material(case),
        exercise="exercise-" + case,
        local_goal=case != "W3",
        teacher_supplement=supplement,
    )
    return store.issue(
        b, ACCESS, work, call_limit=2 if case == "W2" and not retest else 1
    ), b


def send_once(case, mid, config, system, body, deadline, metrics, log, **rounds):
    """Runs at the exact outbound boundary and records only final answer and aggregates."""
    digest = check_payload(case, mid, system, body, **rounds)
    if config["id"] != mid or config["max_tokens"] != 8192 or config["fallback"]:
        raise ValueError("提供方或输出预算不符")
    if series(**rounds).payload is not None:
        official.check_profile(config)
        if config["model"] != "deepseek-flash" or config["thinking"] is not True:
            raise ValueError("W4 单题复测只允许原模型与原思考设置")
    log.update(
        prompt_sha256=digest,
        model=config["model"],
        options=official.options(config, False),
        started=datetime.now(CHINA).isoformat(timespec="seconds"),
    )
    claim(case, mid, digest, **rounds)
    try:
        answer, count = _remote(config, system, body, deadline, metrics=metrics)
        if re.search(r"(?i)\bsk-[a-z0-9_-]{12,}|bearer\s+\S+|<think>", answer):
            raise ValueError("响应需要隔离")
        log["answer"] = answer
        return answer, count
    finally:
        log["metrics"] = {
            k: v
            for k, v in metrics.items()
            if k
            in (
                "input",
                "output",
                "cached",
                "reasoning",
                "total",
                "finish",
                "returned_model",
            )
        }


_remote = models.remote_chat


def trial(version, case, mid, mode, configs=None, **rounds):
    batch = series(**rounds)
    if (case, mid) not in batch.schedule:
        raise ValueError("请求超出授权")
    path = batch.results / f"{case}-{mid}.json"
    if mode == "live" and (
        path.exists() or (batch.guards / (path.stem + ".lock")).exists()
    ):
        print(path.stem, "already reserved; no request", flush=True)
        return None
    log = {"case": case, "provider": mid}
    if mode == "replay":
        saved = json.loads(path.read_text("utf8"))
        if not saved.get("answer"):
            print(path.stem, "no answer to replay", flush=True)
            return None
    task, b = issue(version, case, mid, retest=batch.edition > 1)
    seen = False

    def transport(m, system, body, deadline, *, metrics):
        nonlocal seen
        if seen or m["id"] != mid or m["max_tokens"] != 8192:
            raise RuntimeError("超出单次测试范围")
        seen = True
        if mode == "live":
            return send_once(
                case,
                mid,
                configs[mid],
                system,
                body,
                deadline,
                metrics,
                log,
                **rounds,
            )
        if mode == "simulate":
            if batch.edition > 1:
                check_payload(case, mid, system, body, **rounds)
            parts = providers.prompts()
            if (
                system != ("\n\n".join(parts) if mid == BACKUP else parts[0])
                or decode(body) != material(case).model_dump()
            ):
                raise ValueError("模拟材料不一致")
            answer = json.dumps(EXAMPLES[case + "_draft"], ensure_ascii=False)
        else:
            if (
                saved["case"] != case
                or saved["provider"] != mid
                or check_payload(case, mid, system, body, **rounds)
                != saved["prompt_sha256"]
                or (
                    batch.payload is not None
                    and saved["prompt_version"] != batch.prompt
                )
            ):
                raise ValueError("回放材料不一致")
            answer = saved["answer"]
        metrics.update(finish="stop")
        return answer, None

    version_tag = (
        providers.PROMPT_VERSION
        if mode == "simulate" and batch.edition == 1
        else batch.prompt
    )
    with (
        patch.object(models, "remote_chat", transport),
        patch.object(providers, "PROMPT_VERSION", version_tag),
    ):
        row = collaboration.run(task, proof_access=ACCESS)
        receipt = json.loads(row["result"])
        if not seen or row["citations"] or set(receipt) != set(EXAMPLES["W2_receipt"]):
            raise RuntimeError("证明交付异常")
        doc = store.read_artifact(receipt["artifact_id"], ACCESS)
        report = doc["report"]
        event = db.one(
            """SELECT status,trigger_name,duration_ms,tokens FROM proof_attempts
                      WHERE request_id=%s AND provider=%s""",
            (b.request_id, mid),
        )
        if (
            not event
            or len(report["analyses"]) > 1
            or report["verification"] != "待核验"
        ):
            raise RuntimeError("调用或审阅记录异常")
        log.update(
            event,
            outcome=receipt["outcome"],
            resume=report["resume"],
            notes=report["notes"],
            accepted=bool(report["analyses"]),
            prompt_version=version_tag,
        )
        if mode == "live":
            if "started" not in log:
                raise RuntimeError("请求没有成功占用名额")
            batch.results.mkdir(exist_ok=True)
            with path.open("x", encoding="utf8") as file:
                json.dump(log, file, ensure_ascii=False, indent=2)
        if mode == "simulate" and not log["accepted"]:
            raise RuntimeError("模拟校验未通过")
        print(
            path.stem,
            event["status"],
            receipt["outcome"],
            event["duration_ms"],
            "ms",
            event["tokens"],
            "tokens",
            report["resume"],
            flush=True,
        )
    return log


def execute(mode, **rounds):
    if mode not in ("live", "simulate", "replay") or db.URL:
        raise SystemExit("评测配置无效")
    batch = series(**rounds)
    if mode == "live" and all(
        (batch.results / f"{c}-{m}.json").exists()
        or (batch.guards / f"{c}-{m}.lock").exists()
        for c, m in batch.schedule
    ):
        print("本轮测试名额均已占用，未发出请求。")
        return
    for case, mid in batch.schedule:
        material(case)
    started_here = db.control("status", check=False).returncode != 0
    db.start()
    try:
        configs = (
            (settings((PRIMARY,)) if batch.edition > 1 else settings())
            if mode == "live"
            else None
        )
        summaries = []
        with sandbox() as version:
            for case, mid in batch.schedule:
                record = trial(version, case, mid, mode, configs, **rounds)
                if record is not None and mode == "replay":
                    summaries.append(
                        {
                            k: record[k]
                            for k in (
                                "case",
                                "provider",
                                "outcome",
                                "accepted",
                                "resume",
                                "notes",
                                "prompt_version",
                            )
                        }
                    )
        if mode == "replay":
            suffix = f"_v{batch.edition}" if batch.edition > 1 else ""
            (ROOT / f"proof_replay{suffix}.json").write_text(
                json.dumps(summaries, ensure_ascii=False, indent=2) + "\n",
                encoding="utf8",
            )
    finally:
        if started_here:
            db.control("stop", "-m", "smart", "-w", "-t", "8", check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--simulate", action="store_true")
    group.add_argument("--replay", action="store_true")
    group.add_argument(
        "--live-2114", action="store_true", help="仅执行第 2.1.14 步授权的五次真实请求"
    )
    group.add_argument(
        "--live-2114-v2",
        action="store_true",
        help="第二轮仅 DeepSeek，每题一次，可能计费",
    )
    group.add_argument("--simulate-v2", action="store_true")
    group.add_argument("--replay-v2", action="store_true")
    group.add_argument("--simulate-v3", action="store_true")
    group.add_argument("--replay-v3", action="store_true")
    group.add_argument(
        "--live-2114-v3",
        action="store_true",
        help="仅第三版 W4，DeepSeek 一次，可能计费",
    )
    group.add_argument("--simulate-v4", action="store_true")
    group.add_argument("--replay-v4", action="store_true")
    group.add_argument(
        "--live-2114-v4",
        action="store_true",
        help="仅第四版 W4，DeepSeek 一次，可能计费",
    )
    args = parser.parse_args()
    mode = (
        "live"
        if args.live_2114 or args.live_2114_v2 or args.live_2114_v3 or args.live_2114_v4
        else "simulate"
        if args.simulate or args.simulate_v2 or args.simulate_v3 or args.simulate_v4
        else "replay"
    )
    execute(
        mode,
        v2=args.live_2114_v2 or args.simulate_v2 or args.replay_v2,
        v3=args.live_2114_v3 or args.simulate_v3 or args.replay_v3,
        v4=args.live_2114_v4 or args.simulate_v4 or args.replay_v4,
    )
