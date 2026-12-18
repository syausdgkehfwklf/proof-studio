"""Local, conservative T5–T7 checks. Structural consistency is not a proof of truth."""

import re
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter

from .. import notation
from .contracts import Checks, Resume
from .diagnosis import (
    active_assumption,
    integer_witness_problem,
    is_reductio,
    opposite,
    prime_product,
)
from .expressions import compact, conclusion_parts, conclusion_text


@dataclass
class Inspection:
    notes: list[str] = field(default_factory=list)
    graphs: list[dict] = field(default_factory=list)
    failure: Resume | None = None
    summary: Checks | None = None

    def fail(self, step, at, reason):
        if not self.failure:
            self.failure = Resume(step=step, at=at, reason=reason)
        self.notes.append(f"{at or step} · {reason}")


def check_evidence(node, facts, invalid, case):
    refs = set(node.refs)
    if not refs <= facts.keys() or refs & invalid:
        return "引用了不存在的材料或已指出的错误行。"
    goals = sorted(k for k in refs if facts[k].role == "goal")
    if goals:
        return (
            "不能把待证目标 "
            + "、".join(goals)
            + " 列为依据。请单列题设条件并核对本步推理。"
        )
    if node.origin in ("教师原始内容", "知识库检索内容"):
        if len(refs) != 1:
            return "原句只能对应一个片段。"
        f = facts[node.refs[0]]
        if node.claim != f.text or (node.origin == "知识库检索内容") != (
            f.role == "reference"
        ):
            return "原文或来源与指定材料不一致。"
    if node.origin == "大模型补全内容" and case == "statement":
        return "只有命题时不得把自主推理标成原证补步。"
    if (
        any(f.role == "goal" and f.text == node.claim for f in facts.values())
        and node.kind != "conclude"
    ):
        return "不能把待证命题本身当作前提。"
    if any(facts[k].text == node.claim for k in invalid if k in facts):
        return "错误原句不得充当修正路径的前提。"
    return None


def arithmetic(text):
    """Recompute only explicit integer relations, never evaluate arbitrary expressions."""
    notes = []
    for rel in notation.relations(text):
        m = re.fullmatch(r"([0-9]{1,18})([∣∤])([0-9]{1,18})", rel)
        if not m:
            continue
        a, b = int(m[1]), int(m[3])
        if a == 0 or (b % a == 0) != (m[2] == "∣"):
            return notes, f"请核对整数关系 {rel}。"
        notes.append(f"复算 {rel}，{b} 除以 {a} 的余数为 {b % a}。")
    for m in re.finditer(
        r"(?<![\w.])([0-9]{1,12})\s*[×*]\s*([0-9]{1,12})\s*=\s*([0-9]{1,24})(?![\w.])",
        text,
    ):
        a, b, c = map(int, m.groups())
        if a * b != c:
            return notes, f"乘法不符，{a} × {b} = {a * b}。"
        notes.append(f"复算乘积 {a} × {b} = {c}。")
    return notes, None


def check_math(node, nodes, packet):
    # Named direct premises in the explanation must appear in the dependency list.
    cited = set(
        re.findall(
            r"(?<![A-Za-z0-9_])([A-Z])(?=\s*(?:给出|覆盖|可知|知|得|的乘积|中取))",
            node.why,
        )
    )
    if (cited & nodes.keys()) - set(node.deps) - {node.id}:
        return "理由明确使用的直接前提没有列全。"
    if node.kind in ("derive", "conclude", "discharge", "join") and not node.deps:
        return "推理缺少直接前提。"
    if node.kind == "given" and any(
        f.role == "goal" and f.text == node.claim for f in packet.facts
    ):
        return "待证结论不能用作已知。"
    # A direct citation of an unapproved named theorem requires review.
    for rule in re.findall(r"(?:根据|依据|应用|利用|引用)《([^》]+)》", node.why):
        if rule not in packet.allowed_rules:
            return "引用的规则不在获准清单，请补证或说明适用条件。"
    if node.kind == "conclude":
        expected = notation.relations(packet.objective)
        actual = notation.relations(conclusion_text(node.claim))
        if expected and actual and expected[-1] != actual[-1]:
            return "结论中的整除关系与目标不一致。"
    return None


def scope_error(node, nodes, branches):
    inherited = set().union(*(set(nodes[k].scope) for k in node.deps))
    if node.kind in {"case", "assume"}:
        inherited.add(node.id)
    closes = set(node.closes)
    if not closes <= inherited or (
        closes and node.kind not in {"join", "discharge", "conclude"}
    ):
        return "解除的假设无效。"
    if node.kind == "discharge" and not closes:
        return "未指出要解除的假设。"
    if set(node.scope) != inherited - closes:
        if node.scope and not node.deps and node.kind not in {"assume", "case"}:
            return "本步保留了局部假设，缺少能承接该假设的直接前驱。"
        return "局部假设丢失或超出适用范围。"
    if node.kind == "join" and not closes:
        return "分类汇合需要明确解除分支条件。"
    for split, cases in branches.items():
        involved = inherited & cases
        if node.kind == "case" and node.id in cases and split not in node.deps:
            return "分类条件缺少分支起点。"
        if not involved:
            continue
        if involved & closes:
            if node.kind != "join" or len(cases) < 2 or not cases <= closes:
                return "分类汇合未覆盖全部已列分支。"
            ends = [nodes[k] for k in node.deps if set(nodes[k].scope) & cases]
            if any(not any(c in n.scope for n in ends) for c in cases):
                return "分支终点缺失。"
            if len({n.claim.strip(" 。.") for n in ends}) != 1:
                return "各分支未得出相同的目标，须核对后汇合。"
        elif len(involved) > 1:
            return "不同分支的局部结论不能互为前提。"
    return None


def successors(deps):
    outgoing = {k: [] for k in deps}
    for k, prior in deps.items():
        for p in prior:
            if p in outgoing:
                outgoing[p].append(k)
    return outgoing


def reachable(starts, edges):
    seen = set()
    todo = list(starts)
    while todo:
        key = todo.pop()
        if key not in seen:
            todo.extend(edges.get(key, []))
            seen.add(key)
    return seen


def graph_view(path, bad):
    """Quarantine doubtful nodes and descendants. Preserve independently checked parts."""
    deps = {n.id: n.deps for n in path.nodes}
    blocked = reachable(bad, successors(deps))
    safe = {k: prev for k, prev in deps.items() if k not in blocked}
    return {
        "kind": "candidate",
        "path": path.id,
        "end": path.end if not bad else None,
        "predecessors": safe,
        "successors": successors(safe),
        "affected": [k for k in deps if k in blocked],
        "independent": [n.model_dump() for n in path.nodes if bad and n.id in safe],
    }


def check_issues(draft, facts, invalid, local_target, repair, result):
    false = any(i.kind == "false" for i in draft.issues)
    if repair and repair.assumption and (false or repair.line.ref not in invalid):
        result.fail(
            "T6",
            repair.line.ref,
            repair.guidance() + "不能仅凭这一步推理有误就判定原命题为假。",
        )
        # A false verdict stops graph delivery. Still explain the missing evidence
        # in the rejected attempt without treating its nodes as checked results.
        for path in draft.paths:
            problem = repair.path_problem(path)
            if problem:
                result.notes.append(f"{problem[0]} · {problem[1]}")
    if invalid and draft.case != "error":
        result.fail("T5", None, "存在明确的无效推断，需按错误证明处理。")
    if false and draft.paths:
        result.fail("T6", None, "命题判假须单列具体反例，不能同时提交证明路径。")
    if draft.case == "error" and not (invalid or false):
        result.fail("T5", None, "未标出错误原句或反例。")
    if draft.case == "gap" and not any(
        i.kind in ("omission", "missing") for i in draft.issues
    ):
        result.fail("T5", None, "没有说明省略处或缺少的条件。")
    if draft.case != "statement" and all(
        f.role == "goal" for f in facts.values() if f.role != "reference"
    ):
        result.fail("T5", None, "只有命题，缺少所称的原证明。")
    has_goal = any(f.role == "goal" for f in facts.values())
    for issue in draft.issues:
        fact = facts.get(issue.at)
        if issue.kind == "invalid" and fact and fact.role != "line":
            result.fail("T5", issue.at, "局部推断错误须指向待核的原证明行。")
        if issue.kind == "false":
            if fact and fact.role != "goal":
                result.fail(
                    "T6",
                    issue.at,
                    "判假应针对原命题。局部推断无效请用 invalid 标注原句。",
                )
            if issue.at is None and has_goal:
                result.fail("T6", None, "请指出反例针对的目标行。")
        if local_target and (
            issue.kind == "invalid"
            or (issue.kind == "false" and repair and repair.assumption)
        ):
            contrary = opposite(local_target)
            if contrary in notation.relations(issue.repair):
                result.fail(
                    "T6",
                    issue.at,
                    f"请在诊断中说明 {contrary} 的适用前提。相反结论不能替代修正目标 {local_target}。",
                )
        if (
            issue.kind == "omission"
            and issue.at in facts
            and re.search(r".+[，,。](?:故|所以|因而|因此|从而)", facts[issue.at].text)
        ):
            result.notes.append(
                f"{issue.at} 已写出理由和结论，请区分可选展开与实际缺步。"
            )
        if (
            (issue.at and issue.at not in facts)
            or not set(issue.affected) <= facts.keys()
            or issue.kind == "invalid"
            and issue.at is None
        ):
            result.fail("T5", issue.at, "诊断位置无法回到原材料。")
        if issue.kind == "false" and not issue.example:
            result.fail("T6", issue.at, "命题判假需要具体反例及其适用范围。")
        if issue.example:
            notes, problem = arithmetic(issue.example.facts)
            result.notes.extend(notes)
            if problem:
                result.fail("T6", issue.at, problem)
            elif issue.kind == "false" and fact and fact.role == "goal":
                problem = integer_witness_problem(fact.text, issue.example)
                if problem:
                    result.fail("T6", issue.at, problem)
            elif repair and issue.kind == "invalid" and issue.at == repair.line.ref:
                problem = repair.example_problem(issue.example)
                if problem:
                    result.fail("T6", issue.at, problem)
                elif repair.assumption:
                    result.notes.append(
                        f"已复算相邻整数、素性和整除关系。反例仅检验 {issue.at} 的直接推断，"
                        f"未满足 {repair.assumption.ref} 的穷尽反设。"
                    )
    return false


def inspect(draft, packet, local_goal=False):
    result = Inspection()
    facts = {f.ref: f for f in packet.facts}
    invalid = {i.at for i in draft.issues if i.kind == "invalid" and i.at}
    repair = prime_product(packet) if local_goal else None
    target = notation.relations(packet.objective)
    local_target = target[0] if local_goal and len(target) == 1 else None
    assumptions = [f for f in packet.facts if is_reductio(f)]
    under_assumption = (
        local_goal
        and len(assumptions) == 1
        and re.search(r"(?:反设|反证假设)(?:下|成立时)", compact(packet.objective))
    )
    false = check_issues(draft, facts, invalid, local_target, repair, result)
    keys = [n.id for p in draft.paths for n in p.nodes]
    if len(set(keys)) != len(keys) or len({p.id for p in draft.paths}) != len(
        draft.paths
    ):
        result.fail("T7", None, "路径或节点编号重复。")
    if result.failure:
        return result

    ancestors = {}
    for path in draft.paths:
        nodes = {n.id: n for n in path.nodes}
        deps = {n.id: n.deps for n in path.nodes}
        branches = {
            n.id: {x.id for x in path.nodes if x.kind == "case" and n.id in x.deps}
            for n in path.nodes
            if n.kind == "split"
        }
        bad = set()

        def mark(step, key, message, bad=bad):
            result.fail(step, key, message)
            if key:
                bad.add(key)

        try:
            tuple(TopologicalSorter(deps).static_order())
        except CycleError as exc:
            mark("T7", exc.args[1][0], "局部推理存在依赖环。")
        seen = set()
        discharged = set()
        for n in path.nodes:
            if not set(n.deps) <= seen:
                mark("T7", n.id, "前驱缺失、位于后方或跨越路径。")
                seen.add(n.id)
                continue
            seen.add(n.id)
            if any(discharged.intersection(nodes[d].scope) for d in n.deps):
                mark("T7", n.id, "不能再次使用已解除假设下的局部结论。")
            discharged.update(n.closes)
            ancestors[n.id] = reachable(n.deps, deps)
            err = check_evidence(n, facts, invalid, draft.case)
            if err:
                mark("T5", n.id, err)
            if n.kind != "assume" and any(
                k in facts and is_reductio(facts[k]) and n.claim == facts[k].text
                for k in n.refs
            ):
                mark("T7", n.id, "明确给出的反设须用 assume 引入并跟踪其作用范围。")
            if repair:
                problem = repair.source_problem(n, nodes)
                if problem:
                    mark("T7", n.id, problem)
            reason = scope_error(n, nodes, branches)
            if reason:
                mark("T7", n.id, reason)
            if n.kind == "case" and len(set(n.deps) & branches.keys()) != 1:
                mark("T7", n.id, "分支没有唯一分类起点。")
            if n.kind == "split" and len(branches[n.id]) < 2:
                mark("T7", n.id, "分类未列出完整分支。")
            err = check_math(n, nodes, packet)
            if err:
                mark("T6", n.id, err)
            notes, problem = arithmetic(n.claim)
            result.notes.extend(notes)
            if problem:
                mark("T6", n.id, problem)

        if path.end:
            end = path.nodes[-1]
            if (
                invalid
                and local_target
                and opposite(local_target) in notation.relations(end.claim)
            ):
                mark(
                    "T6", end.id, f"终点含相反结论，须单独给出修正目标 {local_target}。"
                )
            if repair:
                problem = repair.path_problem(path)
                if problem:
                    mark("T6", *problem)
            elif under_assumption and not active_assumption(path, assumptions[0]):
                mark(
                    "T7",
                    end.id,
                    f"局部目标要求保留题设反设 {assumptions[0].ref}，请核对引用与作用范围。",
                )
            if path.end != end.id:
                mark("T7", end.id, "结论未落在本路径的终点。")
            elif end.kind not in {"join", "discharge", "conclude"}:
                mark(
                    "T7", end.id, "终点被标为 " + end.kind + "，请确认目标是否已完成。"
                )
            if reachable([end.id], deps) != nodes.keys():
                mark("T7", end.id, "终点未覆盖本路径的全部步骤。")
            for key in end.scope:
                premise = nodes.get(key)
                if not (
                    local_goal
                    and premise
                    and premise.kind == "assume"
                    and premise.refs
                    and all(
                        k in facts and facts[k].role == "given" for k in premise.refs
                    )
                ):
                    mark("T7", end.id, f"完整目标仍保留未解除的假设 {key}。")
            if end.scope and not bad:
                result.notes.append(
                    "仅达到局部目标，仍依赖假设 " + "、".join(end.scope) + "。"
                )
        elif not any(
            i.kind in {"missing", "ambiguous", "conflict", "unresolved", "invalid"}
            for i in draft.issues
        ):
            mark("T7", path.nodes[-1].id, "无终点的路径必须说明缺口。")
        if "归纳" in path.method:
            result.notes.append("请核对归纳起点、适用范围及调用对象是否严格更小。")
            text = "".join(n.why + n.claim for n in path.nodes)
            if not (
                re.search(r"基础|起点|初始|基例|起始|最小", text)
                and re.search(r"更小|严格小于|小于|[<＜]|[−-]\s*1", text)
            ):
                mark("T6", path.nodes[-1].id, "缺少可核对的归纳基础或递减依据。")
        if branches:
            result.notes.append("分支已按编号核对，分类是否穷尽仍须结合命题复核。")
        if path.end and repair and repair.assumption and not bad:
            result.notes.append(
                f"{repair.line.ref} 的修正路径已关联反设 {repair.assumption.ref}、"
                f"素因子 {repair.factor.ref} 和乘积 {repair.definition.ref}。"
            )
            assertion, excluded = conclusion_parts(end.claim)
            if excluded or "的依据是" in assertion:
                note = f"{end.id} 的局部结论为 {repair.goal}。"
                if excluded:
                    note += f"原文排除的是仅凭 {excluded} 直接推出该结论的理由。"
                result.notes.append(note + "建议将解释单列在 why 中。")
        result.graphs.append(graph_view(path, bad))

    for t in draft.teaching:
        if t.node not in ancestors or not set(t.back) <= ancestors[t.node]:
            result.fail("T7", t.node, "教学回查位置不在当前步骤的上游。")
    if result.failure:
        return result
    incomplete = (
        not draft.paths
        or any(not p.end for p in draft.paths)
        or any(
            i.kind in {"missing", "ambiguous", "conflict", "unresolved"}
            for i in draft.issues
        )
    )
    result.summary = Checks(
        evidence="review"
        if any(i.kind == "conflict" for i in draft.issues)
        else "matched",
        math="counterexample" if false else "incomplete" if incomplete else "review",
        graph="none" if not draft.paths else "partial" if incomplete else "consistent",
    )
    return result
