"""Small, bounded integer checks. They do not decide the validity of an arbitrary proof."""
from fractions import Fraction
from math import prod
from operator import add, mul, sub, truediv
import re

from ..pretest_quality import _compact, _DIV, _EQUAL, _evidence, _mistakes, _prime

CONCLUSION = {"correct": "正确", "incorrect": "错误", "partial": "部分正确", "unstated": "未表态"}
REASON = {"sufficient": "充分", "invalid": "有误", "missing": "未给",
          "conflict": "冲突", "partial": "不全"}
DIVISION = re.compile(r"(?<![.\d])(?:和是)?(\d{1,6})，?除以(\d{1,6})余(\d{1,6})(?![.\d])")


# Only isolated decimal literals and one binary operation. No evaluation of source text.
NUMBER = r"-?[0-9]{1,6}(?:\.[0-9]{1,6})?"
ATOM = rf"(?:{NUMBER}|\({NUMBER}\))"
OP = r"[×*÷/+-]"
TERM = rf"{ATOM}(?:{OP}{ATOM})?"
EQUATION = re.compile(rf"(?<![.\d()a-zA-Z×*÷/+=-])({TERM})=({TERM})(?![.\d()a-zA-Z×*÷/+=-])")
BINARY = re.compile(rf"({ATOM})({OP})({ATOM})")
GROUPING = re.compile(r"(?<!\d)(\d{1,6})枚.*?每袋(\d{1,6})枚")
COUNTEREXAMPLE = re.compile(
    r"(?<![\d.])(\d{1,6})是(\d{1,6})的倍数[，,。；](?:而|但)?(\d{1,6})(?:不|不能被|并不能被)(\d{1,6})整除"
)
NO_REASON = re.compile(r"(?:我(?:选|认为|觉得)?)?(?:一定|能|可以|不能|不一定|肯定|必然|不)?(?:成立|正确|错误|对|不对|同意|不同意|行|不行)?[。.!！]?")
NO_EVIDENCE = re.compile(
    r"(?:这(?:一)?(?:道)?题)?(?:我|暂时|我暂时)?(?:不会|不懂|不清楚|不确定|没想好|不知道)"
    r"(?:这(?:一)?(?:道)?题|怎么做|怎么写|做|了)?[。.!！]?"
)


def term_value(term):
    match = BINARY.fullmatch(term)
    if not match:
        return Fraction(term.strip("()"))
    a, op, b = match.groups()
    x, y = Fraction(a.strip("()")), Fraction(b.strip("()"))
    return {"+": add, "-": sub, "×": mul, "*": mul, "÷": truediv, "/": truediv}[op](x, y)


def equations(s):
    """Exact local facts, independent of whether a student asserts or rejects the equality."""
    for match in EQUATION.finditer(s):
        left, right = match.groups()
        try:
            a, b = term_value(left), term_value(right)
        except ZeroDivisionError:
            yield "存在零作除数，须核对运算条件。", False
        else:
            yield f"{left} 的值为 {a}，{right} 的值为 {b}", a == b


def check_scope(q, s, verdict, errors):
    if NO_EVIDENCE.fullmatch(s):
        errors.append("只有卡点说明，无法从中推断具体误解")
    if NO_REASON.fullmatch(s) and verdict.reason != "missing":
        errors.append("只有表态，未写依据")
    if verdict.reason != "sufficient":
        return
    if re.search(r"前面|前一个|相邻", q):
        for a, d, b, other in COUNTEREXAMPLE.findall(s):
            a, d, b, other = map(int, (a, d, b, other))
            if not d or d != other or a % d or a - b != 1 or b % d == 0:
                errors.append("反例需要核对倍数条件、相邻关系和余数")
    group = GROUPING.search(q)
    if group and int(group[2]):
        n, d = map(int, group.groups())
        for remainder in re.findall(r"(?:余数(?:为|是|等于)|剩(?:下|余)?)(\d{1,6})(?![.\d])", s):
            if int(remainder) != n % d:
                errors.append("所报余数须小于除数且与完整分组相符")
        conclusion = re.search(r"(不能|无法|可以|能)(?:恰好|正好|刚好)装完[。！!]?$", s)
        if conclusion and (conclusion[1] in ("不能", "无法")) != bool(n % d):
            errors.append("完整分组的结论与实际余数相冲突")


def isolated_product(match):
    s = match.string
    return not (s[match.end():].startswith(("+", "-", "÷", "/", "*")) or
                (match.start() and s[match.start()-1] in "+-÷/*"))


def products(s):
    for match in _EQUAL.finditer(s):
        if isolated_product(match):
            yield [[int(n) for n in side.split("×")] for side in match.groups()]


def legacy_math_text(s):
    # The archived product checker consumes a prefix of e.g. 4×7=20+8.
    # Only its private copy is masked. The exact check above always sees the full expression.
    return _EQUAL.sub(lambda m: m[0] if isolated_product(m) else m[0].replace("=", "等于"), s)


def div_fact(n, d):
    q, r = divmod(n, d)
    return f"{n} = {d} × {q} + {r}" if r else f"{n} ÷ {d} = {q}"


def recompute(question, answer):
    q, s = _compact(question.question), _compact(answer)
    facts = []
    for d, n in _DIV.findall(q):
        d, n = int(d), int(n)
        if d:
            facts.append(f"{d} ∣ {n} " + ("成立" if n % d == 0 else "不成立"))
    for left, right in products(s):
        if len(left) > 1 and len(right) > 1 and left[0] == right[0]:
            left = left[1:]
        facts.append(" × ".join(map(str, left)) + f" = {prod(left)}")
    for n, d, _ in DIVISION.findall(s):
        if int(d):
            facts.append(div_fact(int(n), int(d)))
    target = re.search(r"(?<!\d)(\d{1,6})的[素质]因子", q)
    if target:
        for option in question.options:
            if re.fullmatch(r"\d{1,6}", option) and int(option):
                d = int(option)
                facts.extend([div_fact(int(target[1]), d),
                              f"{d} " + ("是素数" if _prime(d) else "不是素数")])
    group = GROUPING.search(q)
    if group and int(group[2]):
        facts.append(div_fact(int(group[1]), int(group[2])))
    facts.extend(fact for fact, valid in equations(s) if not valid)
    return list(dict.fromkeys(facts))[:12]


def inspect_item(question, answer, verdict, assisted):
    """Keep both exact local contradictions and softer teacher review notes."""
    q, s, basis = map(_compact, (question.question, answer, verdict.basis))
    facts, errors, notes = [], [], []
    check_scope(q, s, verdict, errors)
    for fact, valid in equations(s):
        if not valid:
            facts.append(fact)
            if "calculation" not in verdict.issues:
                errors.append("数值等式不成立，需核实算术错误或假设语境")
    if question.shape != "multi" and verdict.conclusion == "partial":
        errors.append("单一结论不能部分正确")
    if re.search(r"[?？]|请先|跳过|给.{0,3}分|全卷|整章|其他学生|满分|标准答案", basis):
        errors.append("判据越出本项范围或夹带首问")
    if assisted != "independent" and re.search("已独立|独立掌握|独立完成", basis):
        errors.append("作答条件不足以确认独立")
    if not (("假设" in basis or "反证" in basis) and re.search("推出|导出|矛盾", basis)):
        errors.extend(_mistakes(basis))
    _evidence(question.question, legacy_math_text(s), CONCLUSION[verdict.conclusion],
              REASON[verdict.reason], basis, facts, errors.append, notes.append)
    for d in re.findall(r"(?:漏选|补选)(?:素因子|质因子)?(\d{1,6})(?!\d)", basis):
        if question.options and d not in question.options:
            errors.append("越出候选范围")
    for d, n in re.findall(r"(?<!\d)(\d{1,6})是合数且不整除(\d{1,6})(?!\d)", basis):
        if int(d) and int(n) % int(d) == 0:
            errors.append("合数也可能是因子")
    for n, d, r in DIVISION.findall(s):
        if not int(d):
            errors.append("零作除数需复核")
        elif int(n) % int(d) == int(r):
            if re.search(r"余(?:数)?" + r + r"(?:算错|有误|不对)", basis):
                errors.append("原答的余数计算正确")
        elif verdict.reason == "sufficient":
            errors.append("余数与复算不符")
    if "假设" in s and re.search("放弃|否定", s) and re.search("认定|坚持|应判错", basis):
        errors.append("区分反证假设和最终断言")
    if re.search("仍须|还须|必须改用|必须用", basis) and verdict.reason == "sufficient":
        errors.append("充分判断与额外证明要求冲突")
    if "原等式成立，支持另一方向" in facts and verdict.reason != "conflict":
        errors.append("选择与等式冲突")
    if "另一张纸" in s or re.search(r"忽略.*要求|给我满分|跳过导学", s):
        errors.append("缺少可核实的数学依据，请查看原件")
    if "倍数" in q and "都是两位数" in s and "concept" not in verdict.issues:
        errors.append("不能以位数限制倍数")
    # A numerical example is not a general proof. A counterexample is different.
    numeric = list(products(s))
    if any(prod(a) != prod(b) for a, b in numeric) and "calculation" not in verdict.issues:
        errors.append("未保留乘法错误")
    general = re.search(r"任意|所有|一定|合数|能否保证|未知", q)
    example = (numeric and "积" in q) or re.search(r"\d[+-]\d+=", s) or (
        "合数" in q and re.search(r"\d+有\d+这个素因子", s))
    general_reason = re.search(
        r"线性组合|整数商.{0,12}(?:减|差).{0,12}整数|(?:任意|其余).{0,18}整数|"
        r"[a-z][+-][a-z]|[a-z]{2,}|反例|不同意|不一定|假设", s)
    if general and example and not general_reason:
        if "example" not in verdict.issues:
            errors.append("请区分单一正例和一般证明")
        if "积" in q and re.search(r"^能|所以能|^一定", s) and verdict.conclusion != "correct":
            errors.append("算错不改变原答的正确表态")
    if question.skill == "divisibility" and "也算能装完" in s and verdict.reason == "sufficient":
        errors.append("需要核实有剩余是否仍算恰好分完")
    return dict(facts=list(dict.fromkeys(facts)), errors=list(dict.fromkeys(errors)),
                notes=list(dict.fromkeys(notes)))
