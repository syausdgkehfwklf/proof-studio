import json
import math
import re
import time
from base64 import urlsafe_b64encode
from functools import lru_cache
from hashlib import sha256
from threading import Lock
from urllib.parse import urlsplit

import httpx
import numpy as np
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from . import db, library, official

LOCAL = "Qwen2.5-0.5B-Instruct"
gate = Lock()
TIMEOUT = 45


def cipher():
    return Fernet(urlsafe_b64encode(sha256(db.secret("vault.key").encode()).digest()))


def validate_endpoint(url, model):
    try:
        p = urlsplit(url)
        if p.port == 0 or "\\" in url or any(c.isspace() for c in url):
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "模型地址格式错误") from None
    if (
        not p.hostname
        or p.username
        or p.password
        or p.query
        or p.fragment
        or (
            p.scheme != "https"
            and not (
                p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1")
            )
        )
    ):
        raise HTTPException(
            422, "需要 HTTPS 服务地址或本机 HTTP 地址，不能在地址内包含凭据"
        )
    if re.search(r"(^|[/_.:-])(?:chat)?gpt", model.lower()) or p.hostname in (
        "api.openai.com",
        "chatgpt.com",
    ):
        raise HTTPException(422, "课堂运行请选择非 GPT 模型")


@lru_cache(maxsize=1)
def engine():
    return library.engine("chat")


def local_chat(system, question, temperature, limit, deadline):
    if not gate.acquire(timeout=max(0, deadline - time.monotonic())):
        raise TimeoutError()
    try:
        tokenizer, session = engine()

        def encode(text):
            return tokenizer.encode(
                text.replace("<|", "＜|"), add_special_tokens=False
            ).ids

        def raw(text):
            return tokenizer.encode(text, add_special_tokens=False).ids

        ids = (
            raw("<|im_start|>system\n")
            + encode(system)[:1100]
            + raw("<|im_end|>\n<|im_start|>user\n")
            + encode(question)[-700:]
            + raw("<|im_end|>\n<|im_start|>assistant\n")
        )
        cache_names = [
            i.name for i in session.get_inputs() if i.name.startswith("past_key_values")
        ]
        cache = [np.zeros((1, 2, 0, 64), dtype=np.float32)] * len(cache_names)
        total = 0
        generated = []
        for block in [ids[i : i + 96] for i in range(0, len(ids), 96)]:
            # Prefill in small blocks to bound memory used by the logits tensor.
            if time.monotonic() > deadline:
                raise TimeoutError()
            logits, *cache = infer(session, cache_names, cache, block, total)
            total += len(block)
        for _ in range(limit):
            if time.monotonic() > deadline:
                raise TimeoutError()
            scores = logits[0, -1].copy()
            if temperature <= 0.01:
                token = int(np.argmax(scores))
            else:
                top = np.argpartition(scores, -24)[-24:]
                weight = np.exp((scores[top] - scores[top].max()) / temperature)
                token = int(np.random.choice(top, p=weight / weight.sum()))
            if token in (151643, 151645):
                break
            generated.append(token)
            logits, *cache = infer(session, cache_names, cache, [token], total)
            total += 1
        return tokenizer.decode(generated).strip(), total
    finally:
        gate.release()


def infer(session, names, cache, ids, total):
    return session.run(
        None,
        dict(zip(names, cache))
        | {
            "input_ids": np.array([ids], dtype=np.int64),
            "attention_mask": np.ones((1, total + len(ids)), dtype=np.int64),
            "position_ids": np.arange(total, total + len(ids), dtype=np.int64)[None, :],
        },
    )


class ResponseError(ValueError):
    """Only fixed local diagnostics may reach the UI."""


def remote_chat(m, system, question, deadline, probe=False, *, metrics=None):
    direct = m["id"] in official.PROFILES
    if direct:
        official.check_profile(m)
        if probe:
            system, question = "简洁作答。", official.QUESTION
    validate_endpoint(m["endpoint"], m["model"])
    headers = {}
    key = ""
    if m["key_cipher"]:
        key = cipher().decrypt(m["key_cipher"].encode()).decode()
        if direct:
            official.check_key(key, m["id"])
        headers["Authorization"] = "Bearer " + key
    payload = {
        "model": m["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ],
    }
    if direct:
        payload.update(official.options(m, probe))
    else:
        payload.update(temperature=m["temperature"], max_tokens=m["max_tokens"])
    with httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=max(0.1, deadline - time.monotonic()),
    ) as client:
        with client.stream(
            "POST",
            m["endpoint"].rstrip("/") + "/chat/completions",
            json=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline:
                    raise TimeoutError()
                data.extend(chunk)
                if len(data) > 1_000_000:
                    raise ValueError()
    out = json.loads(data)
    if metrics is not None:
        # Keep aggregate usage, never headers, response IDs, or reasoning content.
        usage = out.get("usage") or {}
        prompt = usage.get("prompt_tokens_details") or {}
        completion = usage.get("completion_tokens_details") or {}
        counts = {
            "input": usage.get("prompt_tokens"),
            "cached": usage.get("prompt_cache_hit_tokens", prompt.get("cached_tokens")),
            "output": usage.get("completion_tokens"),
            "reasoning": completion.get("reasoning_tokens"),
            "total": usage.get("total_tokens"),
        }
        metrics.update({k: v for k, v in counts.items() if type(v) is int and v >= 0})
        version = out.get("model")
        if isinstance(version, str) and re.fullmatch(r"[\w./:-]{1,100}", version):
            metrics["returned_model"] = (
                version.replace(key, "[已隐藏]") if key else version
            )
    choice = out["choices"][0]
    if metrics is not None and choice.get("finish_reason") in (
        "stop",
        "length",
        "content_filter",
    ):
        metrics["finish"] = choice["finish_reason"]
    if choice.get("finish_reason") == "length":
        raise ResponseError(
            "回复已达到输出上限，未获得完整答案。请调整输出上限或关闭思考后重试"
        )
    if choice.get("finish_reason") == "content_filter":
        raise ResponseError("服务未返回可用回答，请检查问题内容")
    answer = (choice["message"].get("content") or "").strip()
    if not answer:
        raise ResponseError("未收到最终回答，请核对模型及输出上限")
    if key:
        answer = answer.replace(key, "[已隐藏]")
    count = (out.get("usage") or {}).get("total_tokens")
    return answer, count if isinstance(
        count, int
    ) and 0 <= count <= 2147483647 else None


def invoke(mid, system, question, task_id=None, *, probe=False, end=None):
    original = db.one("SELECT * FROM models WHERE id=%s", (mid,))
    if not original:
        raise HTTPException(404, "模型不存在")
    chain = [original]
    if not probe and original["fallback"]:
        chain.append(
            db.one("SELECT * FROM models WHERE id=%s", (original["fallback"],))
        )
    if any(m["provider"] == "simulation" for m in chain):
        raise HTTPException(403, "隔离模拟配置不执行推理")
    if probe and mid in official.PROFILES:
        official.check_profile(original)
    budget = (
        official.TIMEOUT
        if any(m["id"] in official.PROFILES for m in chain)
        else TIMEOUT
    )
    deadline = min(end or math.inf, time.monotonic() + budget)
    message = "模型未返回有效内容"
    for m in chain:
        for attempt in range(1 if probe else 2):
            started = time.monotonic()
            remaining = deadline - started
            if remaining <= 0:
                raise HTTPException(504, "模型调用超时")
            count = None
            retry = False
            status = "failed"
            try:
                if m["provider"] == "local":
                    answer, count = local_chat(
                        system, question, m["temperature"], m["max_tokens"], deadline
                    )
                else:
                    limit = official.TIMEOUT if m["id"] in official.PROFILES else 20
                    answer, count = remote_chat(
                        m, system, question, min(deadline, started + limit), probe
                    )
                if not answer:
                    raise ValueError()
                status = "done"
                return answer
            except HTTPException as e:
                message = e.detail
            except InvalidToken:
                message = "本机无法解密已保存的 API Key，请重新填写该平台的密钥"
            except ResponseError as e:
                message = str(e)
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                retry = code in (429, 502, 503, 504, 500)
                hint = {
                    400: "请检查模型与请求参数",
                    401: "请核对该平台的密钥是否正确、有效",
                    402: "请检查账户余额和可用额度",
                    403: "请检查密钥权限、服务开通情况和账户额度",
                    404: "请核对接口地址与模型标识",
                    429: "请求过多或额度不足，请检查配额后再试",
                }.get(code, "请核对服务状态和配置")
                message = f"模型接口返回 HTTP {code}，{hint}"
            except (TimeoutError, httpx.TimeoutException):
                message = "模型响应超时"
                retry = True
                status = "timeout"
            except httpx.TransportError:
                message = "无法连接模型服务"
                retry = True
            except Exception:
                message = "模型不可用或返回格式异常，请检查模型配置"
            finally:
                call = db.one(
                    """INSERT INTO model_calls(model_id,task_id,status,duration_ms,tokens)
                          VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                    (
                        m["id"],
                        task_id,
                        status,
                        int((time.monotonic() - started) * 1000),
                        count,
                    ),
                )
                if probe and mid in official.PROFILES:
                    # A key may have been replaced while this request was in flight.
                    db.one(
                        """UPDATE models SET last_probe_id=%s
                           WHERE id=%s AND key_cipher=%s RETURNING id""",
                        (call["id"], mid, m["key_cipher"]),
                    )
            if not retry:
                break
    raise HTTPException(504 if "超时" in message else 502, message)
