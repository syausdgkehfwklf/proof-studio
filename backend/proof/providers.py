"""T4. One committed reservation per matter and provider. No generic retries."""

import re
import time
from dataclasses import dataclass
from functools import lru_cache

import httpx
from fastapi import HTTPException

from .. import db, models, official
from . import sources, store
from .contracts import BACKUP, PRIMARY

RESERVE_SECONDS = 3
MIN_BACKUP_SECONDS = 70
TOKEN_CAP = 8192
PROMPT_VERSION = "proof-prompt/4"


@lru_cache(maxsize=1)
def original_prompts():
    # Keep one reviewed source of truth. Refuse accidental changes to either block.
    doc = (db.ROOT / "docs/math-proof/SYSTEM_PROMPT.md").read_text("utf-8")
    blocks = re.findall(r"^```text\n(.*?)\n```$", doc, flags=re.MULTILINE | re.DOTALL)
    if [db.fingerprint(t) for t in blocks] != [
        "1d786dc6d91a00e7828ca38f75bf5285e3cb8abab5ff7a33bd6d212d927c225b",
        "3abc097d1bb34a124aae8c98621877e1d2fe6965b1d9a9ec8dadf740944daa56",
    ]:
        raise RuntimeError("请核对已审阅的提示词版本")
    return tuple(blocks)


@lru_cache(maxsize=3)
def output_rules(version=2):
    digests = {
        2: "aa75da3147c65d7d2d1627756f3cbba1ec0aea54ebd015a5f79e736ffaddc202",
        3: "93db03568499a0b07ddc9382fcf05d60f1aa53b40c045c6d48d1cef7d9773e64",
        4: "f5cc9d7e9bf3661b00e3d9631558d44df81a27d57934b69a0a059f332189ac5d",
    }
    if version not in digests:
        raise RuntimeError("未知输出规则")
    doc = (db.ROOT / f"docs/math-proof/SYSTEM_PROMPT_V{version}.md").read_text("utf-8")
    blocks = re.findall(r"^```text\n(.*?)\n```$", doc, flags=re.MULTILINE | re.DOTALL)
    if len(blocks) != 1 or db.fingerprint(blocks[0]) != digests[version]:
        raise RuntimeError(f"请核对第 {version} 版输出规则")
    return blocks[0]


def prompts(version=None):
    version = PROMPT_VERSION if version is None else version
    base, extra = original_prompts()
    if version == "proof-prompt/1":
        return base, extra
    if version not in {"proof-prompt/2", "proof-prompt/3", "proof-prompt/4"}:
        raise RuntimeError("未知提示词版本")
    base += "\n\n" + output_rules()
    # Each revision of the diagnosis block replaces the previous one.
    if version != "proof-prompt/2":
        base += "\n\n" + output_rules(int(version.rsplit("/", 1)[1]))
    return base, extra


@dataclass
class Answer:
    provider: str
    trigger: str
    status: str
    content: str | None = None
    temporary: bool = False


def reserve(g, s, provider, trigger, deadline, clock):
    b = g.binding
    if provider not in b.providers:
        return None
    with db.connect() as con:
        if not store.active(con, g) or not sources.current(con, b, s):
            return None
        m = con.execute(
            "SELECT * FROM models WHERE id=%s FOR SHARE", (provider,)
        ).fetchone()
        if not m:
            return None
        try:
            official.check_profile(m)
        except HTTPException:
            return None
        m["max_tokens"] = min(m["max_tokens"], TOKEN_CAP)
        limit = con.execute(
            "SELECT call_limit FROM proof_matters WHERE id=%s FOR UPDATE",
            (b.matter_id,),
        ).fetchone()["call_limit"]
        used = con.execute(
            "SELECT provider FROM proof_attempts WHERE matter=%s", (b.matter_id,)
        ).fetchall()
        if len(used) >= limit or any(x["provider"] == provider for x in used):
            return None
        remaining = deadline - clock()
        if remaining <= 0 or (
            trigger == "temporary_failure" and remaining < MIN_BACKUP_SECONDS
        ):
            return None
        con.execute(
            """INSERT INTO proof_attempts(matter,provider,request_id,trigger_name)
            VALUES(%s,%s,%s,%s)""",
            (b.matter_id, provider, b.request_id, trigger),
        )
        return m


def temporary_error(response):
    if response.status_code in (502, 503):
        return True
    # An unclassified 429 may be an exhausted account. Only a confirmed short
    # request-rate limit may trigger a second service.
    retry = response.headers.get("retry-after", "")
    return (
        response.status_code == 429
        and bool(re.fullmatch(r"\d{1,2}", retry))
        and 0 < int(retry) <= 20
        and response.headers.get("x-ratelimit-remaining-requests") == "0"
    )


def attempt(g, s, mid, trigger, deadline, clock):
    base, extra = prompts()
    system = base + ("\n\n" + extra if trigger == "teacher_request" else "")
    body = s.packet.model_dump_json()
    m = reserve(g, s, mid, trigger, deadline, clock)
    if not m:
        return Answer(mid, trigger, "unavailable")
    started = clock()
    metrics = {}
    result = Answer(mid, trigger, "invalid")
    try:
        if started >= deadline:
            raise TimeoutError
        content, _ = models.remote_chat(m, system, body, deadline, metrics=metrics)
        if clock() > deadline:
            raise TimeoutError
        if metrics.get("finish") == "stop" and content.strip():
            result = Answer(mid, trigger, "done", content)
    except httpx.HTTPStatusError as exc:
        result.status = f"http_{exc.response.status_code}"
        result.temporary = temporary_error(exc.response)
    except (TimeoutError, httpx.TimeoutException):
        result.status = "timeout"
    except httpx.TransportError:
        result.status = "transport"
    except models.ResponseError:
        result.status = {"length": "truncated", "content_filter": "filtered"}.get(
            metrics.get("finish"), "empty"
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        HTTPException,
        models.InvalidToken,
    ):
        result.status = "invalid"
    finally:
        duration = int((clock() - started) * 1000)
        count = metrics.get("total")
        if type(count) is not int or not 0 <= count < 2**31:
            count = None
        with db.connect() as con:
            con.execute(
                """UPDATE proof_attempts SET status=%s,duration_ms=%s,tokens=%s
                WHERE request_id=%s AND provider=%s""",
                (result.status, duration, count, g.binding.request_id, mid),
            )
            con.execute(
                """INSERT INTO model_calls(model_id,task_id,status,duration_ms,tokens)
                VALUES(%s,%s,%s,%s,%s)""",
                (mid, g.binding.task_id, result.status, duration, count),
            )
    return result


def request_analysis(g, s, chain_deadline, *, clock=time.monotonic):
    deadline = min(chain_deadline, clock() + official.TIMEOUT) - RESERVE_SECONDS
    if g.binding.purpose == "supplement":
        return attempt(g, s, BACKUP, "teacher_request", deadline, clock)
    answer = attempt(g, s, PRIMARY, "primary", deadline, clock)
    if answer.temporary and deadline - clock() >= MIN_BACKUP_SECONDS:
        other = attempt(g, s, BACKUP, "temporary_failure", deadline, clock)
        if other.status != "unavailable":
            return other
    return answer
