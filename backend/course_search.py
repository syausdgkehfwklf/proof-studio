"""Scoped retrieval. Only the server constructs a classroom scope."""

import re
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from . import db, library, notation
from .course_store import disputed, entries


@dataclass(frozen=True)
class Scope:
    course: str
    material: str
    audience: str
    stage: str
    topic: str = ""
    version: int | None = None
    node: str = ""
    level: int = 1


def miss(reason="当前范围内缺少可核对的依据。", status="missing"):
    return {"status": status, "message": reason, "items": [], "citations": []}


def compact(text):
    return re.sub(r"\s+", "", notation.normalize(text))


def resolve_edition(con, scope):
    if not scope.course or not scope.material:
        return None
    params = [scope.course, scope.material]
    condition = "state='live'"
    if scope.version is not None:
        condition = "id=%s"
        params.append(scope.version)
        if scope.audience != "review":
            condition += " AND state IN ('live','superseded')"
    return con.execute(
        f"""SELECT id,course,material,title,digest,revision,state,origin
        FROM kb_versions WHERE course=%s AND material=%s AND {condition} FOR SHARE""",
        params,
    ).fetchone()


def rank(con, version, rows, query):
    """Score only the permitted entries. Compute exact distances for this small set."""
    terms = sorted(notation.tokens(query))
    q = compact(query).strip("。?!.")
    vector = library.embed(notation.normalize(query)[:500])
    candidates = con.execute(
        """SELECT code, terms, terms && %s::text[] AS overlap,
        1-(embedding <=> %s::vector) AS similarity FROM kb_entries
        WHERE version=%s AND code=ANY(%s)""",
        (terms, vector, version, list(rows)),
    ).fetchall()
    rels = notation.relations(query)
    if rels:
        # Never substitute mere semantic proximity for direction, polarity or case.
        if len(rels) > 1 and re.search(
            r"推出|推得|推导|因此|从而|所以|就能|[⇒→]|=>|可得|蕴含", q
        ):
            issue = next(
                (
                    k
                    for k, r in rows.items()
                    if tuple(r["data"]["misconception"]) == rels
                ),
                None,
            )
            return (issue, "易错推断") if issue else (None, "")
        if len(rels) > 1:
            return None, "请指定要核对的单条整除关系或说明推断方向。"
        for key, row in rows.items():
            x = row["data"]
            if not x["misconception"] and rels[0] in {
                compact(f) for f in x["formulas"]
            }:
                return key, "公式"
        if any("p" in notation.symbols(r) for r in rels):
            return None, "请说明小写 p 指哪个数，不能将它视为大写 P。"
        return None, "未找到方向、符号和否定条件均一致的整除关系。"
    if "∣" in q or "∤" in q or re.search(r"整除[A-Za-z0-9]+[+\-×·*/^_⋯]", q):
        return None, "请核对整除符号两侧的表达式。"
    exact = [
        k for k, r in rows.items() if q in {compact(f) for f in r["data"]["formulas"]}
    ]
    if exact:
        return exact[0], "公式"
    # Filter punctuation and conversational filler before measuring keyword coverage.
    focus = re.sub(
        r"为什么|为什么能|怎么|怎样|如何|请问|请|解释|什么|课件|证明|定理|第\d+页|原文|原句|寻找|这条|是否|可以|能否|[吗呢的？?。，,]",
        "",
        q,
    )
    words = notation.tokens(focus) or set(terms)
    scores = []
    for row in candidates:
        key = row["code"]
        data = rows[key]["data"]
        if data["misconception"]:
            continue
        aliases = [compact(a) for a in (data["title"], *data["aliases"])]
        phrase = max([len(a) for a in aliases if len(a) >= 2 and a in q] or [0])
        named = q in aliases or focus in aliases
        overlap = len(words.intersection(row["terms"])) / max(1, len(words))
        sem = float(row["similarity"])
        if not (phrase or named or (row["overlap"] and overlap >= 0.4 and sem >= 0.42)):
            continue
        # Exact single expressions may never be matched via tokenized prose.
        if (
            q in notation.symbols(q)
            or re.fullmatch(r"[A-Za-z0-9₀-₉ᵢₖₙ₊₋⁰¹²³⁴-⁹⁺⁻=+*/().<>≥≤\-]+", q)
        ) and not named:
            continue
        if len(words) >= 5 and overlap < 0.26 and phrase < 4:
            continue
        score = (
            (2.0 if named else 0) + min(phrase, 10) * 0.19 + 0.57 * overlap + 0.43 * sem
        )
        scores.append((score, -rows[key]["position"], key))
    return (max(scores)[2], "关键词与向量") if scores else (None, "")


def chain(rows, root):
    """Return the target and its direct evidence. Deeper steps are independently locatable."""
    x = rows[root]["data"]
    return [root, *x["prior"], *x["basis"]]


def snapshot(con, v, scope, result):
    node = result.get("root", scope.node)
    con.execute(
        """INSERT INTO kb_snapshots(version,audience,stage,topic,node,result)
        VALUES (%s,%s,%s,%s,%s,%s)""",
        (v["id"], scope.audience, scope.stage, scope.topic, node, Jsonb(result)),
    )
    return result


def retrieve(scope, query="", *, original=False, allow_candidate=False):
    audit = scope.audience == "review" and scope.stage == "review"
    guide = scope.audience == "guide" and scope.stage == "guided"
    proof = scope.audience == "proof" and scope.stage == "prepare"
    if (
        not (audit or guide or proof)
        or (not audit and not scope.topic)
        or (guide and not scope.node)
    ):
        return miss("本阶段不开放这项内容。", "closed")
    with db.connect() as con:
        v = resolve_edition(con, scope)
        if not v or v["state"] == "withdrawn":
            return miss("当前范围没有可用版本。", "closed")
        rows = entries(con, v["id"])
        blocked = disputed(con, v["id"], rows)
        allowed = {
            k: r
            for k, r in rows.items()
            if (not scope.topic or r["topic"] == scope.topic)
            and (
                audit
                or (
                    k not in blocked
                    and r["released"]
                    and r["verification"] in ("已人工核验", "已形式化验证")
                )
            )
        }
        if not allowed or (scope.node and scope.node not in allowed):
            return miss("当前范围没有可用条目。", "closed")
        if scope.node:
            allowed = {scope.node: allowed[scope.node]}
        if guide:
            # A positive projection. Do not serialize proof data, titles from uploads,
            # query text, other hint levels, raw quotes, file names or preview URLs.
            row = allowed[scope.node]
            x = row["data"]
            if not row["hints_allowed"] or not 1 <= scope.level <= len(x["hints"]):
                return miss("当前没有已开放的提示。", "closed")
            result = {
                "status": "hint",
                "hint": x["hints"][scope.level - 1],
                "source": {"revision": v["revision"], "page": x["refs"][0]["page"]},
            }
            return snapshot(con, v, scope, result)
        query = query.strip()
        normalized = compact(query)
        original = original or bool(
            re.search("只要.*原|只看.*原|原文|原句|原话", normalized)
        )
        page_match = re.search(r"第(\d{1,5})页", normalized)
        if page_match:
            allowed = {
                k: r
                for k, r in allowed.items()
                if any(f["page"] == int(page_match[1]) for f in r["data"]["refs"])
            }
        if (
            original
            and "P" in notation.symbols(query)
            and any(r["data"]["shorthand"] for r in allowed.values())
        ):
            return miss(
                "原课件直接写出乘积 p₁p₂⋯pₖ。大写 P 是整理简写，原文没有这一定义。",
                "shorthand",
            )
        if scope.node and not query:
            root, match = scope.node, "节点"
        elif query and allowed:
            root, match = rank(con, v["id"], allowed, query)
        else:
            root, match = None, ""
        if not root or root not in allowed:
            result = miss(
                match or "当前范围内缺少可核对的依据。",
                "clarify" if match.startswith("请") else "missing",
            )
            if allow_candidate and not original and not match and audit:
                result["next"] = "仅可另行提交待核验的教师复核候选，无课件引文。"
            return snapshot(con, v, scope, result)
        if original and allowed[root]["data"]["misconception"]:
            return miss("该诊断属于教学整理，不能作为课件原句。")
        keys = [root] if original else chain(rows, root)
        if not audit and any(
            k in blocked
            or not rows[k]["released"]
            or rows[k]["verification"] not in ("已人工核验", "已形式化验证")
            for k in keys
        ):
            return miss("依赖依据仍需复核。", "closed")
        items, citations = [], []
        for k in keys:
            r = rows[k]
            x = r["data"]
            if not original:
                item = {
                    field: x[field]
                    for field in (
                        "code",
                        "topic",
                        "kind",
                        "title",
                        "path",
                        "body",
                        "prior",
                        "basis",
                        "formulas",
                        "shorthand",
                    )
                }
                item.update(
                    verification=r["verification"],
                    disputed=k in blocked,
                    source="教学整理",
                    hints_allowed=r["hints_allowed"],
                )
                if audit:
                    item["hints"] = x["hints"]
                items.append(item)
            for ref in x["refs"]:
                if original and page_match and ref["page"] != int(page_match[1]):
                    continue
                citations.append(
                    dict(
                        **ref,
                        code=k,
                        title=v["title"],
                        revision=v["revision"],
                        version=v["id"],
                        digest=v["digest"],
                        origin=v["origin"]["type"],
                        via="知识库检索内容",
                    )
                )
        result = {
            "status": "disputed" if root in blocked else "found",
            "version": v["id"],
            "revision": v["revision"],
            "state": v["state"],
            "root": root,
            "match": match,
            "items": items,
            "citations": citations,
        }
        if audit:
            result["issues"] = con.execute(
                """SELECT id,code,note FROM kb_issues
                WHERE version=%s AND resolution IS NULL ORDER BY id""",
                (v["id"],),
            ).fetchall()
        return snapshot(con, v, scope, result)
