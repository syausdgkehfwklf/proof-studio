"""Opt-in, isolated v1 registry. Never called by platform startup."""
from fastapi import HTTPException

from ..proof.registry import record_version
from .contracts import require

AGENT = "Pretest_Diagnosis_Agent"
GUIDE = "Pretest_Guide_Simulator"
STUB = "pretest-simulation-only"
RESERVED = frozenset((AGENT, GUIDE))
SCHEMA = "pretest_lab"


def spec(key):
    require(key in RESERVED, "未登记的前测协作对象")
    if key == AGENT:
        name = "前测诊断智能体"
        capability = "正式前测、单项短诊断、证据校验和经教师确认的起点交接"
        prompt = "按 pretest-draft/1 分项判读。仅接受服务端引用，等待教师决定，不自动评分或推送答案。"
        mode, delegates = "pretest", [GUIDE]
    else:
        name = "模拟导学接收端"
        capability = "接收已审起点、提出单项短诊断、在原断点恢复活动"
        prompt = "仅处理 pretest/1 授权消息。沿用教师确认的问题，保留原图、提示和草稿。"
        mode, delegates = "guide_sim", [AGENT]
    return dict(name=name, capability=capability, prompt=prompt, output_mode=mode, model_id=STUB,
                kb=False, memory=False, delegates=delegates)


def select_lab(con):
    # Exclude public and temporary relations from role lookup. No implicit workbench connection.
    require(not con.autocommit, "前测注册需要事务连接")
    con.execute("SET LOCAL search_path TO pretest_lab, pg_catalog, pg_temp")
    require(con.execute("SELECT current_schema() AS name").fetchone()["name"] == SCHEMA,
            "未创建隔离协作环境")


def _check_stub(con):
    row = con.execute("SELECT * FROM models WHERE id=%s FOR SHARE", (STUB,)).fetchone()
    require(row and row["provider"] == "simulation" and row["model"] == "disabled"
            and not any(row[k] for k in ("endpoint", "key_cipher", "fallback")),
            "隔离环境不能绑定推理服务")


def _check(row, key):
    require(row and all(row[k] == v for k, v in spec(key).items()), "协作权限或角色配置已变化")


def register(con):
    """Register once, keeping prior revision and disabled state. Caller provides the lab transaction."""
    select_lab(con)
    con.execute("""INSERT INTO models(id,name,provider,model)
                   VALUES (%s,'离线模拟 · 不调用模型','simulation','disabled')
                   ON CONFLICT(id) DO NOTHING""", (STUB,))
    _check_stub(con)
    installed = []
    for key in (AGENT, GUIDE):
        created = con.execute(
            """INSERT INTO agents(id,name,capability,prompt,output_mode,model_id,kb,memory,delegates)
               VALUES (%(id)s,%(name)s,%(capability)s,%(prompt)s,%(output_mode)s,
                       %(model_id)s,%(kb)s,%(memory)s,%(delegates)s)
               ON CONFLICT(id) DO NOTHING RETURNING id""", dict(id=key, **spec(key))).fetchone()
        if created:
            record_version(con, key)
            installed.append(key)
        else:
            _check(con.execute("SELECT * FROM agents WHERE id=%s FOR SHARE", (key,)).fetchone(), key)
    return installed


def set_enabled(con, key, enabled):
    require(key in RESERVED and type(enabled) is bool, "角色或启停状态无效")
    select_lab(con)
    updated = con.execute("""UPDATE agents SET enabled=%s,revision=revision+1
                             WHERE id=%s AND enabled<>%s RETURNING revision""",
                          (enabled, key, enabled)).fetchone()
    if updated:
        record_version(con, key)


def authorize(con, sender, receiver):
    require((sender, receiver) in {("platform", AGENT), (AGENT, GUIDE), (GUIDE, AGENT)},
            "未授权的前测路由")
    select_lab(con)
    _check_stub(con)
    keys = [receiver] if sender == "platform" else sorted(RESERVED)
    versions = {}
    for key in keys:
        row = con.execute("SELECT * FROM agents WHERE id=%s FOR SHARE", (key,)).fetchone()
        _check(row, key)
        require(row["enabled"], "协作角色已停用")
        versions[key] = row["revision"]
    return versions


def guard_update(key, spec):
    if key in RESERVED or RESERVED.intersection(spec.delegates) or spec.model_id == STUB:
        raise HTTPException(403, "前测与模拟导学仅允许通过隔离注册程序管理")
