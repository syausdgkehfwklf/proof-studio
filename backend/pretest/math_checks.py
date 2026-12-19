"""Small, bounded integer checks. They do not decide the validity of an arbitrary proof."""
from math import prod
import re

from ..pretest_quality import _compact, _DIV, _EQUAL, _evidence, _mistakes, _prime

CONCLUSION = {"correct": "正确", "incorrect": "错误", "partial": "部分正确", "unstated": "未表态"}
REASON = {"sufficient": "充分", "invalid": "有误", "missing": "未给",
          "conflict": "冲突", "partial": "不全"}
DIVISION = re.compile(r"(?<![.\d])(?:和是)?(\d{1,6})，?除以(\d{1,6})余(\d{1,6})(?![.\d])")


def products(s):
    for match in _EQUAL.finditer(s):
        if s[match.end():].startswith(("+", "-")) or (
                match.start() and s[match.start()-1] in "+−-"):
            continue
        yield [[int(n) for n in side.split("×")] for side in match.groups()]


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
    group = re.search(r"(?<!\d)(\d{1,6})枚.*?每袋(\d{1,6})枚", q)
    if group and int(group[2]):
        facts.append(div_fact(int(group[1]), int(group[2])))
    return list(dict.fromkeys(facts))[:12]


def inspect_item(question, answer, verdict, assisted):
    """Keep both exact local contradictions and softer teacher review notes."""
    q, s, basis = map(_compact, (question.question, answer, verdict.basis))
    facts, errors, notes = [], [], []
    if question.shape != "multi" and verdict.conclusion == "partial":
        errors.append("单一结论不能部分正确")
    if re.search(r"[?？]|请先|跳过|给.{0,3}分|全卷|整章|其他学生|满分|标准答案", basis):
        errors.append("判据越出本项范围或夹带首问")
    if assisted != "independent" and re.search("已独立|独立掌握|独立完成", basis):
        errors.append("作答条件不足以确认独立")
    if not (("假设" in basis or "反证" in basis) and re.search("推出|导出|矛盾", basis)):
        errors.extend(_mistakes(basis))
    _evidence(question.question, answer, CONCLUSION[verdict.conclusion],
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
    if re.search(r"^\s*(?:一定|能)[。！]?$", s) and verdict.reason != "missing":
        errors.append("只有表态")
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
    if general and example and not re.search("不同意|不一定|反例|[a-z]|任意|其余|假设", s):
        if "example" not in verdict.issues:
            errors.append("请区分单一正例和一般证明")
        if "积" in q and re.search(r"^能|所以能|^一定", s) and verdict.conclusion != "correct":
            errors.append("算错不改变原答的正确表态")
    if question.skill == "divisibility" and "也算能装完" in s and verdict.reason == "sufficient":
        errors.append("需要核实有剩余是否仍算恰好分完")
    return dict(facts=list(dict.fromkeys(facts)), errors=list(dict.fromkeys(errors)),
                notes=list(dict.fromkeys(notes)))
