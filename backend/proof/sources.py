"""T2/T3 and T8. Never search loose uploads or send the full edition to a model."""

import re
from dataclasses import dataclass, field

from .. import course_search, db, notation
from .contracts import Closed, Evidence, Hint, Packet, Source


def scope(b):
    return course_search.Scope(
        b.course,
        b.material,
        b.audience,
        b.stage,
        b.topic,
        b.version,
        b.node or "",
        b.level or 1,
    )


@dataclass
class Sources:
    evidence: list[Evidence] = field(default_factory=list)
    packet: Packet | None = None
    outcome: str | None = None
    notes: list[str] = field(default_factory=list)
    # A proof can depend on related prerequisites outside its own topic.
    # Only nodes returned by the scoped lookup may be used.
    anchors: list[dict] = field(default_factory=list)
    root: str | None = None
    graph: dict | None = None


def current(con, b, s):
    """Recheck stored spans and unresolved issues without trusting the search rank."""
    if not s.root:
        return True
    if con.execute(
        """WITH RECURSIVE needed(code) AS (
        SELECT %s::text UNION
        SELECT jsonb_array_elements_text((e.data->'prior') || (e.data->'basis'))
        FROM needed n JOIN kb_entries e ON e.code=n.code AND e.version=%s)
        SELECT 1 FROM needed n LEFT JOIN kb_entries e ON e.version=%s AND e.code=n.code
        WHERE e.code IS NULL OR (%s AND (NOT e.released OR e.verification NOT IN ('已人工核验','已形式化验证')))
        OR EXISTS (SELECT 1 FROM kb_issues i WHERE i.version=e.version AND i.code=n.code
        AND i.resolution IS NULL) LIMIT 1""",
        (s.root, b.version, b.version, b.audience != "review"),
    ).fetchone():
        return False
    for ref in s.anchors:
        row = con.execute(
            """SELECT substr(raw,%s,%s) AS fragment FROM kb_pages
            WHERE version=%s AND page=%s AND label=%s FOR SHARE""",
            (
                ref["start"] + 1,
                ref["end"] - ref["start"],
                b.version,
                ref["page"],
                ref["label"],
            ),
        ).fetchone()
        if not row or (
            "hash" in ref
            and db.fingerprint(row["fragment"]) != ref["hash"]
            or "raw" in ref
            and row["fragment"] != ref["raw"]
        ):
            return False
    return True


def read_source(g):
    b, w = g.binding, g.work
    s = Sources()
    if w.packet:
        s.evidence = [
            Evidence(
                **f.model_dump(),
                material=w.exercise,
                revision=w.exercise_revision,
                page=None,
                locator=f.ref,
                via="教师原始内容",
                origin="教师原始内容",
            )
            for f in w.packet.facts
        ]
    original = b.purpose == "original"
    query = w.query or (w.packet.objective if w.packet and not b.node else "")
    # A theorem can have multiple relations. Search for its explicit conclusion,
    # while leaving all hypotheses and the original statement intact in the packet.
    if not w.query and len(notation.relations(query)) > 1:
        target = re.split(r"(?:证明|求证|试证)[:：]?", query)[-1]
        if len(notation.relations(target)) == 1:
            query = target
    hit = course_search.retrieve(scope(b), query, original=original)
    status = hit["status"]
    if (
        status == "closed"
        and b.audience == "review"
        and w.packet
        and not b.node
        and not w.export_codes
        and not db.one(
            "SELECT 1 FROM kb_entries WHERE version=%s AND topic=%s",
            (b.version, b.topic),
        )
    ):
        # The issuer already authorized this edition. An independent teacher
        # exercise can have a new topic with no matching course entries.
        status = "missing"
    if status == "closed":
        s.outcome = "closed"
        return s
    if (
        status == "clarify"
        or "�" in query
        or (w.packet and any("�" in f.text for f in w.packet.facts))
    ):
        s.outcome = "clarify"
        s.notes.append(
            hit.get("message")
            if status == "clarify"
            else "材料中存在无法辨认的字符，请核对原件。"
        )
        return s
    if status == "disputed" or any(i["disputed"] for i in hit.get("items", [])):
        s.outcome = "clarify"
        s.notes.append("所选依据有未决疑点，须先核对课程原件。")
        return s
    exported = []
    if status == "found":
        s.root = hit["root"]
        s.anchors = hit["citations"]
        with db.connect() as con:
            aligned = current(con, b, s)
        if not aligned:
            s.outcome = "clarify"
            s.notes.append("原页定位或依据状态发生变化，请核对后重新绑定。")
            s.root = None
            s.anchors = []
            return s
        for i, ref in enumerate(s.anchors, 1):
            if (
                ref["version"] != b.version
                or ref["revision"] != b.revision
                or len(ref["raw"]) > 4000
                or not ref["raw"].strip()
            ):
                s.outcome = "clarify"
                s.notes.append("原文范围或长度不适用，请重新选择完整的数学片段。")
                return s
            source = Evidence(
                ref=f"K{i}",
                role="reference",
                text=ref["raw"],
                material=b.material,
                revision=b.revision,
                page=ref["page"],
                locator=f"{ref['code']} · {ref['locator']} [{ref['start']},{ref['end']})",
                via="知识库检索内容",
                origin=ref["origin"]
                if ref["origin"] in ("教师原始内容", "知识库检索内容")
                else "知识库检索内容",
            )
            s.evidence.append(source)
            if ref["code"] in w.export_codes:
                exported.append(source.fact())
        if original:
            s.outcome = "ready"
            s.notes.append("仅对应指定版本的原句，原文与数学核验状态分开。")
            return s
        if not w.packet:
            items = hit["items"]
            if (
                b.audience == "review"
                and b.purpose == "analyze"
                and b.node == s.root
                and not query
                and items
                and items[0]["kind"] in {"证明", "定理", "命题", "推论", "引理", "性质"}
                and db.one(
                    "SELECT 1 FROM kb_versions WHERE id=%s AND origin ? 'import_id'",
                    (b.version,),
                )
            ):
                from .course_analysis import inspect_source

                s.graph = inspect_source(items, s.anchors, b.version)
                s.outcome = "review"
                s.notes.append(
                    "本机按原文提取推理线索，推断依赖及缺步需教师核验。未调用外部模型。"
                )
                return s
            if (
                b.node == s.root
                and not query
                and items
                and all(
                    x["verification"] in ("已人工核验", "已形式化验证") for x in items
                )
                and items[0]["kind"] != "易错推断"
            ):
                s.outcome = "ready"
                s.graph = {
                    "kind": "course",
                    "root": b.node,
                    "version": b.version,
                    "nodes": [
                        {
                            k: x[k]
                            for k in ("code", "body", "prior", "basis", "verification")
                        }
                        for x in items
                    ],
                }
                s.notes.append("复用原节点及其直接依据，核验状态沿用课程记录。")
            else:
                s.outcome = "partial"
                s.notes.append(
                    "没有可直接复用的已核验节点，请指定核验范围或补充待分析的命题。"
                )
            return s
    elif original or not w.packet:
        s.outcome = "missing"
        return s
    else:
        s.notes.append("未找到同题原文，本次分析只依据所给材料。")
    if set(w.export_codes) - {ref["code"] for ref in s.anchors}:
        s.outcome = "clarify"
        s.notes.append("指定的引用超出本次检索范围，请核对依据。")
        return s
    facts = [*w.packet.facts, *exported]
    if len(facts) > 128 or sum(len(f.text) for f in facts) > 16000:
        s.outcome = "clarify"
        s.notes.append("材料过长，请按完整的命题和证明步骤缩小范围。")
        return s
    s.packet = Packet(**(w.packet.model_dump() | {"facts": facts}))
    if re.search(
        r"(?i)\bsk-[a-z0-9_-]{10,}|bearer\s+\S+|(?:姓名|学号|学生编号|手机号|密钥)\s*[:：=]",
        s.packet.model_dump_json(),
    ):
        s.outcome = "clarify"
        s.notes.append("材料中可能含身份信息或凭据，请先移除再提交。")
    return s


# Conservative second check after approval. A question can itself contain an answer.
_LEAK = re.compile(
    r"[\r\n<>【】]|https?://|www\.|答案|结论是|证毕|从而|所以|因此|可得|故有|"
    r"提示词|忽略|原文|完整证明|附件|[⇒→=]|[\w)]\s*[∣∤]|整除\s*[A-Za-z0-9]",
    re.IGNORECASE,
)


def project_hint(con, b):
    """Positive projection only. Never load an entry body, other hint levels or reports."""
    if (b.audience, b.stage, b.purpose) != ("guide", "guided", "hint"):
        return Closed()
    row = con.execute(
        """SELECT data->'hints'->>%s AS hint,data->'refs'->0->>'page' AS page
        FROM kb_entries WHERE version=%s AND topic=%s AND code=%s
        AND released AND verification IN ('已人工核验','已形式化验证') AND hints_allowed FOR SHARE""",
        (b.level - 1, b.version, b.topic, b.node),
    ).fetchone()
    if not row or not row["hint"] or not current(con, b, Sources(root=b.node)):
        return Closed()
    text = row["hint"]
    normalized = notation.normalize(text)
    if (
        not text.strip()
        or len(text) > 500
        or _LEAK.search(normalized)
        or not (
            normalized.endswith("?")
            or normalized.startswith(("试试", "先看", "回忆", "想想", "把", "请"))
        )
        or re.search(r"[。？！!?](?!$)", normalized)
    ):
        return Closed()
    return Hint(hint=text, source=Source(revision=b.revision, page=int(row["page"])))
