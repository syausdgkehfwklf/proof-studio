"""Normalize only unambiguous provenance labels before strict proof/1 verification."""

import re

from pydantic import ValidationError

from .contracts import Draft, decode

# Entire strings, not a prefix test. A label cannot grant a source, review or
# publication status. In particular keep goal references for T5 to reject.
_ORIGINAL = re.compile(
    r"(?:原文 |教师原始(?:内容|结论)，逐字对应 )(L[1-9][0-9]*)"
    r"(?:；由前述补全推理得到（待核验）)?。?"
)
_GENERATED = re.compile(
    r"(大模型补全内容|大模型自主生成内容)"
    r"(?:（从 (L[1-9][0-9]*) 提取(?:题设条件|蕴含前件)，非逐字原文）)?"
    r"(?:，待核验|（待核验）)。?"
)


def parse_candidate(content, packet):
    data = decode(content)
    try:
        return Draft.model_validate(data), []
    except ValidationError as exc:
        # Only this one class of transport mismatch can be reconciled locally.
        for error in exc.errors(include_input=False):
            loc = error["loc"]
            if (
                error["type"] != "literal_error"
                or len(loc) != 5
                or loc[::2] != ("paths", "nodes", "origin")
            ):
                raise

    facts = {f.ref: f for f in packet.facts}
    notes = []
    for path in data["paths"]:
        quoted = {}
        for n in path["nodes"]:
            label = n["origin"]
            if not isinstance(label, str):
                # Leave invalid types untouched for the final strict validator.
                continue
            ref = _ORIGINAL.fullmatch(label)
            generated = _GENERATED.fullmatch(label)
            if ref:
                key = ref[1]
                f = facts.get(key)
                if (
                    not f
                    or f.role not in ("given", "line")
                    or n["claim"] != f.text
                    or key not in n["refs"]
                ):
                    raise ValueError("待核原句与编号不匹配")
                # An extra ref may only repeat the unique source of a directly
                # named predecessor. Never repair a missing edge or invent a ref.
                extra = set(n["refs"]) - {key}
                if not extra <= {quoted.get(k) for k in n["deps"]}:
                    raise ValueError("多出的引文不能由直接前提逐一确认")
                n["origin"] = "教师原始内容"
                n["refs"] = [key]
                notes.append(f"{n['id']} 的来源标注已按 {key} 逐字核对。")
                if extra:
                    notes.append(
                        f"{n['id']} 的 {'、'.join(sorted(extra))} 属于直接前提，保留在前驱节点。"
                    )
            elif generated:
                if generated[2] and generated[2] not in n["refs"]:
                    raise ValueError("补充说明与引文不匹配")
                n["origin"] = generated[1]
                notes.append(
                    f"{n['id']} 保留“{generated[1]}”标签，核验说明由平台单列。"
                )
            if n["origin"] == "教师原始内容" and len(n["refs"]) == 1:
                key = n["refs"][0]
                if (
                    key in facts
                    and facts[key].role in ("given", "line")
                    and n["claim"] == facts[key].text
                ):
                    quoted[n["id"]] = key
    return Draft.model_validate(data), notes
