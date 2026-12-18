"""Local error diagnosis. Only recognize explicit givens, never infer a missing premise."""

import re
from dataclasses import dataclass

from .. import notation
from .contracts import Fact, Packet, Path
from .expressions import (
    asserts_direct_inference,
    compact,
    conclusion_parts,
    explained_goal,
    explicit_goal,
    integer_assignments,
    is_prime,
    linked_facts,
    list_membership,
)


def is_reductio(fact):
    return fact.role == "given" and compact(fact.text).startswith(("反设", "反证假设"))


def active_assumption(path, fact):
    matches = [
        n.id
        for n in path.nodes
        if n.kind == "assume"
        and n.refs == [fact.ref]
        and n.claim == fact.text
        and n.origin == "教师原始内容"
    ]
    if len(matches) == 1 and matches[0] in path.nodes[-1].scope:
        return matches[0]
    return None


def opposite(relation):
    return relation.translate(str.maketrans("∣∤", "∤∣"))


def integer_witness_problem(statement, example):
    """Re-evaluate simple integer implications a|x => b|x or b|x² at a concrete x."""
    match = re.fullmatch(
        r"(?:设([a-zA-Z])为整数,|(?:对)?任意整数([a-zA-Z]),)?"
        r"若([1-9][0-9]{0,8})(?:∣|整除)(?P<var>[a-zA-Z]),?"
        r"(?:则|证明|求证)([1-9][0-9]{0,8})(?:∣|整除)(?P=var)(²)?",
        compact(statement),
    )
    if not match:
        return None
    given, arbitrary, a, variable, b, square = match.groups()
    if (given or arbitrary or variable) != variable:
        return None
    values = re.findall(
        rf"(?<![A-Za-z0-9_]){variable}\s*=\s*(-?[0-9]{{1,18}})(?=\s*[,。;、]|$)",
        notation.normalize(example.facts),
    )
    if len(values) != 1:
        return f"请给出一个具体整数 {variable} 的取值，反向论证不能代替反例。"
    value = int(values[0])
    if value % int(a):
        return f"反例 {variable}={value} 不满足题设 {a}∣{variable}。"
    if (value**2 if square else value) % int(b) == 0:
        return f"反例 {variable}={value} 仍满足原结论，不能据此判假。"
    return None


@dataclass(frozen=True)
class PrimeProduct:
    """An exhaustive prime list, its product and a prime factor of the successor."""

    assumption: Fact | None
    definition: Fact
    factor: Fact
    line: Fact
    base: str
    divisor: str
    product: str
    successor: str
    rules: tuple[str, ...]

    @property
    def goal(self):
        return f"{self.divisor}∣{self.product}"

    def guidance(self):
        if not self.assumption:
            return "未能从题设确认列表穷尽性。请核对原句的推断范围与缺少的条件。"
        return (
            f"原句的直接推断无效。{self.factor.ref} 给出 {self.divisor} 的素性，"
            f"{self.assumption.ref} 假设列表穷尽所有素数。请先核对列表归属，"
            f"再用 {self.definition.ref} 的乘积定义核对 {self.goal}。"
        )

    def member(self, claim):
        # Require an affirmative statement about this divisor and this list.
        text = compact(claim)
        name = self.divisor
        return list_membership(claim, name, self.base) or bool(
            re.fullmatch(
                rf"(?:故|所以|因此)?(?:存在i(?:∈\{{1,⋯,k\}})?,?使(?:得)?)?{name}={self.base}ᵢ",
                text,
            )
            or re.fullmatch(
                rf"(?:故|所以|因此)?{name}(?:是素数[,。](?:故|所以|因此)?{name}?)?"
                r"(?:属于(?:该|原)?列表|在(?:该|原)?列表中)",
                text,
            )
        )

    def source_problem(self, node, nodes):
        """A quoted definition and its use cannot float free of their local sources."""
        if not self.assumption or node.origin != "教师原始内容":
            return None
        if node.refs == [self.definition.ref]:
            prior = self.assumption
        elif node.refs == [self.factor.ref]:
            prior = self.definition
        else:
            return None
        if not any(
            nodes[d].refs == [prior.ref]
            and nodes[d].claim == prior.text
            and nodes[d].origin == "教师原始内容"
            for d in node.deps
        ):
            return f"{node.refs[0]} 缺少直接前提。请先引入 {prior.ref} 对应的节点，再将它列入本步依赖。"
        return None

    def path_problem(self, path: Path):
        """Check the *use* of the assumption, not its presence in a reference list."""
        nodes = path.nodes
        end = nodes[-1]

        def quoted(fact, kinds):
            return [
                n
                for n in nodes
                if n.kind in kinds
                and n.refs == [fact.ref]
                and n.origin == "教师原始内容"
                and n.claim == fact.text
            ]

        if not self.assumption:
            return end.id, self.guidance()
        a = active_assumption(path, self.assumption)
        if a is None:
            return (
                end.id,
                f"未将反设 {self.assumption.ref} 作为有效假设保留到局部终点。",
            )
        products = {
            n.id
            for n in quoted(self.definition, {"define", "given"})
            if a in n.deps and a in n.scope
        }
        factors = {
            n.id
            for n in quoted(self.factor, {"given"})
            if products.intersection(n.deps) and a in n.scope
        }
        if not factors:
            return (
                end.id,
                f"缺少从反设到 {self.definition.ref} 定义及 {self.factor.ref} 素因子的依赖。",
            )
        prime = set(factors)
        for n in nodes:
            if (
                n.kind != "derive"
                or a not in n.scope
                or not factors.intersection(n.deps)
            ):
                continue
            if linked_facts(n.claim, self.divisor, self.successor):
                if n.refs and self.factor.ref not in n.refs:
                    return n.id, f"素因子性质的来源与 {self.factor.ref} 不一致。"
                prime.add(n.id)
            elif not self.member(n.claim) and (
                "素数" in n.claim
                or f"{self.divisor}∤{self.successor}" in notation.relations(n.claim)
            ):
                return n.id, (
                    f"请逐项核对 {self.factor.ref} 给出的素因子性质。"
                    f"可确认 {self.divisor} 是素数且 {self.divisor}∣{self.successor}。"
                )
        members = set()
        for n in nodes:
            if n.kind != "derive" or not self.member(n.claim):
                continue
            if a not in n.scope or a not in n.deps or not prime.intersection(n.deps):
                return n.id, (
                    f"列表归属缺少直接依据。请同时使用反设 {self.assumption.ref} 和"
                    f"来自 {self.factor.ref} 的素性，说明 {self.divisor} 属于该列表。"
                )
            members.add(n.id)
        if not members:
            return (
                end.id,
                f"缺少从反设 {self.assumption.ref} 和素性推出列表归属的明确步骤。",
            )
        # Track linked evidence per path. An unrelated reference or a different path
        # cannot supply the missing edge. Allow intermediate product expansions.
        sources = {self.assumption.ref, self.definition.ref, self.factor.ref}
        supported = set()
        established = set()
        for n in nodes:
            if n.kind not in {"derive", "conclude"} or a not in n.scope:
                continue
            if opposite(self.goal) in notation.relations(n.claim):
                return (
                    n.id,
                    f"不能用相反结论 {opposite(self.goal)} 作为修正 {self.goal} 的步骤。",
                )
            if any(
                asserts_direct_inference(
                    text, self.divisor, self.successor, self.product
                )
                for text in (n.claim, n.why)
            ):
                return n.id, f"修正理由仍在重复 {self.line.ref} 的无效推断。"
            _, excluded = conclusion_parts(n.claim)
            if excluded and excluded != f"{self.divisor}∣{self.successor}":
                return n.id, f"被排除的直接依据与 {self.line.ref} 中的原推断不符。"
            if (members.intersection(n.deps) and products.intersection(n.deps)) or (
                supported.intersection(n.deps)
            ):
                # A bare final restatement must not conceal an earlier false conjunct.
                # A product expansion without a predicate can still support the next step.
                if n.id != end.id and re.search(r"∣|∤|整除|素数", compact(n.claim)):
                    if not (
                        explicit_goal(
                            n, self.divisor, self.product, sources, self.rules
                        )
                        or linked_facts(
                            n.claim, self.divisor, self.successor, product=self.product
                        )
                    ):
                        return (
                            n.id,
                            f"请逐项核对乘积推导，明确推出 {self.goal} 并检查同句中的其他断言。",
                        )
                    established.add(n.id)
                supported.add(n.id)
        if end.id not in supported:
            return (
                end.id,
                f"结论未同时依据列表归属和 {self.definition.ref} 的乘积定义。",
            )
        if explicit_goal(end, self.divisor, self.product, sources, self.rules):
            return None
        if explained_goal(
            end,
            self.divisor,
            self.product,
            self.assumption.ref,
            self.definition.ref,
            self.factor.ref,
        ):
            # An explanation may restate a conclusion, never replace its derivation.
            if established.intersection(end.deps):
                return None
            return end.id, f"解释依据前须由直接前驱明确推出 {self.goal}。"
        return end.id, f"局部修正的终点须明确断言 {self.goal}，不能只提到该关系。"

    def example_problem(self, example):
        # Check the concrete local witness independently of its written remainders.
        values, problem = integer_assignments(
            example.facts,
            (self.product, self.successor, self.divisor),
            prime=self.divisor,
            base=self.base,
        )
        if problem:
            return problem
        product, successor, divisor = values
        if product < 2 or successor != product + 1:
            return f"局部反例未满足 {self.definition.ref} 中的相邻整数条件。"
        if not is_prime(divisor):
            return f"局部反例的 {self.divisor} 必须是素数。"
        if successor % divisor or product % divisor == 0:
            return f"局部反例应满足 {self.divisor}∣{self.successor} 且 {opposite(self.goal)}。"
        if self.assumption and not re.search(
            rf"(?:未|不|没有)(?:能|曾)?(?:满足|覆盖|包含|包括|列出|穷尽).{{0,12}}"
            rf"(?:全部素数|所有素数|反设|{re.escape(self.assumption.ref)}|穷尽性)"
            rf"|(?:只|仅).{{0,10}}(?:局部|推断|理由|{re.escape(self.line.ref)})",
            compact(example.limits),
        ):
            return f"反例的适用范围须说明只检验 {self.line.ref} 的推断，未满足 {self.assumption.ref} 的穷尽反设。"
        return None


def prime_product(packet: Packet) -> PrimeProduct | None:
    """Match a narrow, verifiable local exercise by its formulas, not labels or IDs."""
    targets = notation.relations(packet.objective)
    if len(targets) != 1 or not re.fullmatch(r"[a-zA-Z]∣[a-zA-Z]", targets[0]):
        return None
    divisor, _, product = targets[0]
    given = [(f, compact(f.text)) for f in packet.facts if f.role == "given"]

    def unique(pattern):
        hits = [f for f, text in given if re.fullmatch(pattern, text)]
        return hits[0] if len(hits) == 1 else None

    for line in packet.facts:
        if line.role != "line":
            continue
        match = re.fullmatch(
            rf"(?:由|从){divisor}(?:∣|整除)([a-zA-Z])(?:即可|可)?(?:直接)?"
            rf"(?:推出|得到|得出){divisor}(?:∣|整除){product}",
            compact(line.text),
        )
        if not match:
            continue
        successor = match[1]
        if len({divisor, product, successor}) != 3:
            continue
        factor = unique(
            rf"(?:已取到|取|已取){successor}的(?:一个|任一)?素因子{divisor}"
            rf"|{divisor}(?:是|为){successor}的(?:一个)?素因子"
        )
        if not factor:
            continue
        for definition, text in given:
            product_match = re.fullmatch(
                rf"(?:记|令|设)?{product}=([a-zA-Z])₁⋯\1ₖ[,;]{successor}={product}\+1",
                text,
            )
            if not product_match:
                continue
            base = product_match[1]
            assumption = unique(
                rf"(?:反设|反证假设){base}₁[,、]?⋯[,、]?{base}ₖ(?:是|为)(?:全部|所有)素数(?:,k≥1)?"
            )
            return PrimeProduct(
                assumption,
                definition,
                factor,
                line,
                base,
                divisor,
                product,
                successor,
                tuple(packet.allowed_rules),
            )
    return None
