"""Fixed, independent provider connections. No credential lives in a preset."""

from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True)
class Profile:
    name: str
    provider: str
    endpoint: str
    model: str
    temperature: float


PROFILES = {
    "qwen-official": Profile(
        "Qwen4-Max",
        "qianwenai",
        "https://maas.qianwenaiapi.com/compatible-mode/v1",
        "qwen4-max",
        1.0,
    ),
    "deepseek-official": Profile(
        "DeepSeek V4.1 Flash",
        "deepseek",
        "https://api.deepseek.com",
        "deepseek-flash",
        0.2,
    ),
}
QUESTION = "13 加 8 等于多少？请只回答数字。"
PROBE_LIMIT = 64
TIMEOUT = 90


def provision(conn):
    for mid, p in PROFILES.items():
        conn.execute(
            """INSERT INTO models(id,name,provider,endpoint,model,temperature,max_tokens,thinking)
                 VALUES(%s,%s,%s,%s,%s,%s,8192,true) ON CONFLICT(id) DO NOTHING""",
            (mid, p.name, p.provider, p.endpoint, p.model, p.temperature),
        )


def check_key(key, mid=None):
    if key.startswith("sk-sp-"):
        raise HTTPException(
            422, "千问 Token Plan 密钥不能用于应用后端，请使用按量付费密钥"
        )
    if mid is None:
        return
    if (
        not key.startswith("sk-")
        or not key.isascii()
        or not key.isprintable()
        or " " in key
        or len(key) < 12
    ):
        raise HTTPException(422, "请检查 API Key 的格式，粘贴完整密钥，不要包含空格")
    if mid == "deepseek-official" and key.startswith("sk-ws-"):
        raise HTTPException(422, "这里需要 DeepSeek 开放平台密钥，请检查是否填反了")


def check_profile(m):
    p = PROFILES[m["id"]]
    if (m["provider"], m["endpoint"], m["model"]) != (p.provider, p.endpoint, p.model):
        raise HTTPException(409, "官方模型的服务地址或标识不匹配，已停止发送")
    if not m["key_cipher"]:
        raise HTTPException(422, "请在模型管理中先保存该平台的 API Key")


def options(m, probe):
    """The connection check has a fixed budget, independent of lesson settings."""
    thinking = m["thinking"] and not probe
    limit = PROBE_LIMIT if probe else m["max_tokens"]
    if m["provider"] == "qianwenai":
        fields = {
            "enable_thinking": thinking,
            "max_completion_tokens": limit,
            "temperature": 0.7 if probe else m["temperature"],
        }
        if thinking:
            fields["thinking_budget"] = limit * 3 // 4
    else:
        fields = {
            "thinking": {"type": "enabled" if thinking else "disabled"},
            "max_tokens": limit,
        }
        if not thinking:
            fields["temperature"] = 0.2 if probe else m["temperature"]
    return fields
