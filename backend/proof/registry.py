"""The proof role uses the reviewed provider policy and a server-only task protocol."""

from fastapi import HTTPException

from .contracts import AGENT, PRIMARY
from .providers import prompts

RELAY = "relay"


def config():
    return {
        "name": "数学证明智能体",
        "capability": "拆解证明、补全缺步、诊断错误，生成教师审阅件",
        "prompt": prompts()[0],
        "model_id": PRIMARY,
        "output_mode": "proof",
        "kb": True,
        "memory": False,
        "delegates": [],
    }


def record_version(con, key):
    con.execute(
        """INSERT INTO agent_history(agent_id,revision,config)
           SELECT id,revision,to_jsonb(a) FROM agents a WHERE id=%s
           ON CONFLICT (agent_id,revision) DO NOTHING""",
        (key,),
    )


def register(con):
    """Install once in the caller's transaction. Never reset a disabled role or a revoked grant."""
    spec = config()
    inserted = con.execute(
        """INSERT INTO agents(id,name,capability,prompt,model_id,output_mode,kb,memory,delegates)
           VALUES (%(id)s,%(name)s,%(capability)s,%(prompt)s,%(model_id)s,
                   %(output_mode)s,%(kb)s,%(memory)s,%(delegates)s)
           ON CONFLICT(id) DO NOTHING RETURNING id""",
        {"id": AGENT, **spec},
    ).fetchone()
    if not inserted:
        existing = con.execute("SELECT * FROM agents WHERE id=%s", (AGENT,)).fetchone()
        if any(existing[k] != v for k, v in spec.items()):
            raise HTTPException(409, "数学证明角色与受控配置不一致，请核对版本")
        return False
    record_version(con, AGENT)
    changed = con.execute(
        """UPDATE agents SET delegates=array_append(delegates,%s),revision=revision+1
           WHERE id=%s AND output_mode='forward' AND NOT (%s=ANY(delegates))
           RETURNING id""",
        (AGENT, RELAY, AGENT),
    ).fetchone()
    if changed:
        record_version(con, RELAY)
    return True


def guard_update(key, previous, spec):
    """Generic management may toggle the proof role but cannot sign new delegations."""
    if key == AGENT:
        if spec.model_dump(exclude={"enabled"}) != config():
            raise HTTPException(
                403, "数学证明角色只允许启停，提示词和主备策略由证明服务管理"
            )
    elif spec.output_mode == "proof":
        raise HTTPException(403, "证明模式仅供正式数学证明角色使用")
    had_access = previous is not None and AGENT in previous["delegates"]
    if (AGENT in spec.delegates) != had_access:
        raise HTTPException(403, "通用角色编辑不能变更证明协作授权")
