"""Small, bounded readers for proof notation. Preserve the submitted text verbatim."""

import re
from dataclasses import dataclass
from math import isqrt, prod

from .. import notation


def compact(text):
    return re.sub(r"\s+", "", notation.normalize(text)).strip("。.")


def inline_math(text):
    """Unwrap paired inline delimiters for matching, without interpreting commands."""
    return re.sub(
        r"\$([^$\n]+)\$|\\\(([^()\n]+)\\\)",
        lambda match: match[1] or match[2],
        notation.normalize(text),
    )


def list_membership(claim, name, base):
    """Recognize a positive membership assertion for the specified indexed list."""
    text = inline_math(claim).rstrip("。.")
    text = re.sub(r"\\in(?![a-zA-Z])", "∈", text)
    text = re.sub(r"\\dots(?![a-zA-Z])", "⋯", text)
    text = re.sub(r"\\left(?:\\)?\{|\\\{", "{", text)
    text = re.sub(r"\\right(?:\\)?\}|\\\}", "}", text)
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"^(?:故|所以|因此|从而)", "", text)
    # Require separators. The product p₁⋯pₖ is not the enumeration p₁,…,pₖ.
    text = text.replace("、", ",")
    return text in (
        f"{name}∈{{{base}₁,⋯,{base}ₖ}}",
        f"{name}∈{{{base}₁,{base}₂,⋯,{base}ₖ}}",
    )


_TERM = r"(?:[0-9]{1,9}|[A-Za-z])"
_AND = re.compile(r",?(?:并且|而且|同时|且|并)")
_PRIME = r"(?:是|为)(?:一个)?素数"


def is_prime(value):
    return value >= 2 and all(value % n for n in range(2, isqrt(value) + 1))


def _resolve(term, values):
    return int(term) if term.isdigit() else values.get(term)


@dataclass(frozen=True)
class Predicate:
    left: str
    op: str
    right: str = ""

    def problem(self, values):
        left = _resolve(self.left, values)
        if self.op == "prime":
            if left is None or not is_prime(left):
                return f"无法确认 {self.left} 的素性，请核对取值。"
        else:
            right = _resolve(self.right, values)
            if not left or right is None or (right % left == 0) != (self.op == "∣"):
                return f"请核对局部反例中的整除关系 {self.left}{self.op}{self.right} 及取值。"
        return None


def predicate(text, subject=None):
    """Match the whole conjunct. Only the subject of an adjacent prime fact may repeat implicitly."""
    if m := re.fullmatch(rf"({_TERM}){_PRIME}", text):
        return Predicate(m[1], "prime")
    if subject and text.startswith(("整除", "不整除")):
        text = subject + text
    if m := re.fullmatch(rf"({_TERM})(∣|∤|(?:不|不能|能|可)?整除)({_TERM})", text):
        return Predicate(m[1], "∤" if m[2].startswith(("不", "∤")) else "∣", m[3])
    if m := re.fullmatch(rf"({_TERM})(不|不能|能|可)?被({_TERM})整除", text):
        return Predicate(m[3], "∤" if m[2] in ("不", "不能") else "∣", m[1])
    return None


def linked_facts(claim, divisor, successor, *, product=None):
    """Require primality from the factor alone, or the goal once list membership is proven."""
    text = re.sub(r"^(?:故|因此|所以|从而)", "", compact(inline_math(claim)))
    prime = Predicate(divisor, "prime")
    allowed = {prime, Predicate(divisor, "∣", successor)}
    required = prime
    if product is not None:
        required = Predicate(divisor, "∣", product)
        allowed.add(required)
    found = set()
    subject = None
    for part in re.split("[、,;。且]", _AND.sub("且", text)):
        fact = predicate(part, subject)
        if fact not in allowed:
            return False
        found.add(fact)
        subject = divisor if fact == prime else None
    return required in found


def conclusion_parts(claim):
    """Keep the asserted text and the explicitly denied source as distinct values."""
    original = inline_math(claim)
    text = compact(original)
    tail = re.search(
        r"[,;。](?:(?:该|此|上述)结论(?:并非|不|不能|不可|无法)|(?:而)?(?:不是|并非|不能|并不是))"
        r"(?:仅)?(?:由|从)([A-Za-z0-9]+)(?:∣|整除)([A-Za-z0-9]+)(?:直接)?(?:推出|得到|得出)$",
        text,
    )
    if tail and len(notation.relations(text[: tail.start()])) == 1:
        return text[: tail.start()], f"{tail[1]}∣{tail[2]}"
    return original, None


def conclusion_text(claim):
    return conclusion_parts(claim)[0]


def asserts_direct_inference(text, divisor, successor, product):
    """Recognize an affirmative reuse of the disputed inference, including in why."""

    def divides(target):
        return rf"(?:{divisor}(?:∣|整除){target}|{target}被{divisor}整除)"

    premise, goal = divides(successor), divides(product)
    direct = re.compile(
        rf"(?:故|所以|因此)?(?:"
        rf"(?:仅|只)?(?:由|从|凭|根据){premise},?(?:就|即|便)?(?:可以|可|能)?(?:直接)?(?:推出|得到|得出|得){goal}"
        rf"|{goal}的(?:直接)?(?:依据|理由)是{premise}"
        rf"|{goal}(?:可|可以)?(?:直接)?(?:仅)?(?:由|从){premise}(?:直接)?(?:推出|得到|得出)"
        rf"|{premise}(?:⇒|=>|→){goal})"
    )
    for sentence in re.split("[;。]", compact(inline_math(text))):
        if direct.fullmatch(sentence) or any(
            direct.fullmatch(part) for part in sentence.split(",")
        ):
            return True
    return False


def explicit_goal(node, divisor, product, sources, rules):
    """Accept a bare goal or one qualified by actual, cited premises and an allowed rule."""
    text = re.sub(r"^(?:故|所以|因此|从而)", "", compact(conclusion_text(node.claim)))
    prefix = re.match(
        r"在([A-Za-z0-9_-]+(?:[、,][A-Za-z0-9_-]+)*)(?:及([^,;。]{1,80}?))?下(?:可)?(?:推出|得到|得出|得)",
        text,
    )
    if prefix:
        cited = set(re.split("[、,]", prefix[1]))
        if not cited <= sources.intersection(node.refs) or (
            prefix[2] and prefix[2] not in rules
        ):
            return False
        text = text[prefix.end() :]
    return predicate(text) == Predicate(divisor, "∣", product)


def explained_goal(node, divisor, product, assumption, definition, factor):
    """Match the roles cited in an explanatory restatement of a proven local goal."""
    text = compact(conclusion_text(node.claim))
    if not {assumption, definition, factor} <= set(node.refs):
        return False
    prefix = rf"在反设{re.escape(assumption)}(?:与|和|及)前提{re.escape(factor)}下,?"
    text = re.sub("^" + prefix, "", text)
    target, sep, basis = text.partition("的依据是")
    if not sep or predicate(target) != Predicate(divisor, "∣", product):
        return False
    reasons = re.split("[、,及与和]", basis)
    return len(reasons) == 3 and set(reasons) == {
        f"{divisor}的素性",
        f"{assumption}的穷尽性",
        f"{definition}的乘积定义",
    }


# Only literals and a single binary operation per equality link. No expression execution.
_BINARY = re.compile(rf"({_TERM})([+*×·-])({_TERM})")


def _read_equality(name, rhs, names, values, links):
    for term in rhs.split("="):
        if re.fullmatch(r"[0-9]{1,9}", term):
            value = int(term)
            if value <= 0 or values.setdefault(name, value) != value:
                return f"局部反例中 {name} 的取值须为唯一的正整数。"
        else:
            link = _BINARY.fullmatch(term)
            if not link or name not in names:
                return f"无法逐项核对 {name} 的等式，请给出明确的整数值。"
            links.append((name, *link.groups()))
    return None


def _list_problem(values, base, names, table):
    """Cross-check an optional explicit table or indexed prime list against the product."""
    product = names[0]
    indexed = {
        key: v for key, v in values.items() if key.startswith(base) and len(key) > 1
    }
    if indexed:
        keys = [
            notation.normalize(f"{base}_{{{i}}}") for i in range(1, len(indexed) + 1)
        ]
        if set(keys) != indexed.keys():
            return "局部反例中的列表下标不连续。"
        entries = [indexed[key] for key in keys]
        if table is not None and entries != table:
            return "局部反例中的列表与逐项赋值不一致。"
        table = entries
    if "k" not in names and "k" in values and (not table or values["k"] != len(table)):
        return "请给出与 k 一致的完整素数列表。"
    if table:
        if not all(is_prime(value) for value in table):
            return "局部反例中的列表含有非素数。"
        if prod(table) != values[product]:
            return f"局部反例的列表乘积与 {product} 不符。"
    return None


def integer_assignments(text, names, *, prime=None, base=None):
    """Read explicit assignments first, then check every link irrespective of order."""
    values = {}
    links = []
    assertions = []
    table = None
    text = re.sub(r"\\(?:times|cdot)(?![A-Za-z])", "×", inline_math(text))
    if re.search(r"[0-9]\s+[0-9]", text):
        return None, "局部反例中的整数含有空格，请核对取值。"
    # Split conjunctions before the equality reader sees the right-hand side.
    # A comma may introduce an explicit connector, e.g. “是素数，且 2∣6”.
    text = re.sub(r"[^\S\n]+", "", text).rstrip("。.")
    text = re.sub(r"(^|[。;\n])(?:例如|比如|此时|于是|这时|因此|从而),?", r"\1", text)
    clauses = _AND.sub("且", text)
    for clause in re.split(r"[,;。\n]", clauses):
        if not clause:
            continue
        if base and (
            m := re.fullmatch(
                r"(?:取)?(?:素数)?表为([0-9]{1,9}(?:、[0-9]{1,9})*)", clause
            )
        ):
            entries = list(map(int, m[1].split("、")))
            if table is not None and entries != table:
                return None, "局部反例列出了不同的素数表。"
            table = entries
            continue
        subject = None
        for part in re.split("[、且]", clause):
            part = re.sub(r"^(?:此时|于是|则|故|所以|但|而)?(?:取|令|设)?", "", part)
            if fact := predicate(part, subject):
                assertions.append(fact)
                subject = fact.left if fact.op == "prime" else None
                continue
            subject = None
            name, sep, rhs = part.partition("=")
            if not sep:
                return (
                    None,
                    f"无法逐项核对局部反例中的“{part[:32]}”，请单列赋值和数学事实。",
                )
            if name not in names and not (
                base
                and "k" not in names
                and (name == "k" or re.fullmatch(rf"{base}[₁-₉][₀-₉]?", name))
            ):
                return None, f"无法确认 {name[:20]} 的赋值，请单列明确的整数值。"
            if name == prime and (suffix := re.search(_PRIME + "$", rhs)):
                rhs = rhs[: suffix.start()]
                assertions.append(Predicate(name, "prime"))
                subject = name
            if problem := _read_equality(name, rhs, names, values, links):
                return None, problem

    for name in names:
        if name not in values:
            return None, f"局部反例中 {name} 缺少明确的正整数值。"
    for fact in assertions:
        if problem := fact.problem(values):
            return None, problem
    if base and (problem := _list_problem(values, base, names, table)):
        return None, problem
    for name, left, op, right in links:
        a, b = _resolve(left, values), _resolve(right, values)
        if a is None or b is None:
            return None, f"{name} 的等式中含有未赋值的变量。"
        expected = a + b if op == "+" else a - b if op == "-" else a * b
        if expected != values[name]:
            return (
                None,
                f"{name} 的连等式不成立，{left}{op}{right} = {expected}，与 {values[name]} 不符。",
            )
    return tuple(values[name] for name in names), None
