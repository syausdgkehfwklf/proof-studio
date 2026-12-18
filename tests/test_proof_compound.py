"""Offline controls using independent copies of the fourth W4 response."""

import json
import re

import pytest

from backend.proof import checks
from backend.proof.contracts import PRIMARY, Draft, Fact
from backend.proof.expressions import integer_assignments
from evaluation import proof_trial as trial


@pytest.fixture
def exercise():
    row = json.loads((trial.V4_RESULTS / f"W4-{PRIMARY}.json").read_bytes())
    return trial.material("W4"), Draft.model_validate_json(row["answer"])


def inspect_copy(exercise):
    packet, draft = exercise
    before = draft.model_dump_json()
    result = checks.inspect(draft, packet, True)
    assert before == draft.model_dump_json()
    return result


def expect_review(exercise):
    result = inspect_copy(exercise)
    assert not result.failure, result.notes
    assert result.summary.math == "review" and result.summary.graph == "consistent"
    assert result.graphs[0]["end"] == "n7"


@pytest.mark.parametrize(
    "text",
    [
        "q=2 是素数且 q∣4 且 q∤3，N=P+1=4，P=3。",
        "P=3，N=4，取 q=2。此时 q 为素数并且整除 N，但 P 不能被 q 整除。",
        "P=3，N=4，q=2。N 被 q 整除，同时 q 是素数且 q 不整除 P。",
        r"取 \(P=3\)，$N=4$，此时 $q=2$ 是素数，且 $q\mid N$、$q\nmid P$。",
        "取 k=2，p_1=2，p_2=7，则 P=14，N=P+1=15。q=3 是素数且 q∣N 且 q∤P。",
        "表为 2、7，P=14，N=15，q=3。3∣15 且 3∤14。",
        "例如，取 P=3，N=P+1=4。此时，q=2 是一个素数且 q∣4，但 2∤3。",
    ],
)
def test_several_facts_in_one_sentence(exercise, text):
    exercise[1].issues[0].example.facts = text
    expect_review(exercise)


@pytest.mark.parametrize(
    "text",
    [
        "q=2 是素数且 q∣3",
        "q=2 是素数且 q∤4",
        "q=2 是素数且 q∣N 且 q∣P",
        "q=2 为素数并且不整除 N",
        "q 是素数，且 P 被 q 整除",
        "q∣N，但 N 不能被 q 整除",
        "q∣4 且 q∣R",
        "q 是素数且 r∣N",
        "q 是素数且 N 是素数",
        "4 是素数且 q∣N",
        "q=3 是素数且 q∣4",
        "q=2 是合数且 q∣4",
        "q=2 是素数或 q∣4",
        "若 q=2 是素数且 q∣4",
        "q=2 是素数且 q∣4+1",
        "q=2 是素数且 q∣4，故 q∤N",
        "q=2 是素数且",
        "N=P+2=4 且 q∣N",
        "k=1，p₁=5",
        "k=2，p₁=3",
        "k=1，p₂=3",
        "表为 2、7",
        "表为 3，表为 2、7",
        "表为 3，k=1，p₁=5",
    ],
)
def test_a_true_conjunct_cannot_hide_a_bad_fact(exercise, text):
    exercise[1].issues[0].example.facts = f"P=3，N=P+1=4，q=2。{text}。"
    result = inspect_copy(exercise)
    assert (result.failure.step, result.failure.at) == ("T6", "L4")
    assert not result.summary and not result.graphs


def test_variable_relations_against_exact_products():
    # 2,304 signed relations. Deliberately put the assignments last.
    for divisor in range(1, 13):
        for value in range(1, 49):
            for op in ("∣", "∤"):
                for left, right in (("t", str(value)), (str(divisor), "V")):
                    text = f"{left}{op}{right} 且 V={value}，t={divisor}。"
                    data, error = integer_assignments(text, ("V", "t"))
                    divides = value // divisor * divisor == value
                    expected = divides == (op == "∣")
                    assert (error is None) == expected
                    assert data == ((value, divisor) if expected else None)


@pytest.mark.parametrize(
    "claim",
    [
        "q 为素数并且整除 N。",
        "N 被 q 整除，且 q 是素数。",
        r"故 $q$ 为素数，而且 \(q\mid N\)。",
        "q∣N 同时 q 是素数。",
        "因此 q 是一个素数，q∣N。",
        "q∣N。q 为素数。",
    ],
)
def test_two_consequences_of_the_same_factor(exercise, claim):
    exercise[1].paths[0].nodes[3].claim = claim
    expect_review(exercise)


@pytest.mark.parametrize(
    "claim",
    [
        "q 是素数且 q∤N。",
        "q 是素数且 q∣P。",
        "q 是素数且 r∣N。",
        "q 是素数且 N∣q。",
        "q 是素数且 q∣N 且 q∣P。",
        "q 不是素数且 q∣N。",
        "q 是素数或 q∣N。",
        "若 q 是素数且 q∣N。",
        "q∣N。",
    ],
)
def test_no_silent_use_of_a_claim_fragment(exercise, claim):
    nodes = exercise[1].paths[0].nodes
    nodes[3].claim = claim
    result = inspect_copy(exercise)
    assert not result.summary and result.failure.at in {"n4", "n5"}
    assert result.graphs[0]["affected"][-3:] == ["n5", "n6", "n7"]


def test_a_second_dependency_cannot_hide_a_false_factor_claim(exercise):
    nodes = exercise[1].paths[0].nodes
    nodes[3].claim = "q 是素数且 q∤N。"
    nodes[4].deps.append("n3")
    result = inspect_copy(exercise)
    assert result.failure.at == "n4"
    assert result.graphs[0]["affected"] == ["n4", "n5", "n6", "n7"]


@pytest.mark.parametrize("bare", [False, True])
@pytest.mark.parametrize(
    "claim,valid",
    [
        ("q∣P 且 q∤N。", False),
        ("q∣P 或 q∣N。", False),
        ("q∣P 且 q∣R。", False),
        ("q∣N。", False),
        ("q∣P 且 q∣N。", True),
        ("q 是素数且 q∣P。", True),
        ("q∣P。", True),
    ],
)
def test_product_claim_before_restatement(exercise, claim, valid, bare):
    nodes = exercise[1].paths[0].nodes
    nodes[5].claim = claim
    if bare:
        nodes[6].claim = "q∣P。"
    if valid:
        expect_review(exercise)
    else:
        result = inspect_copy(exercise)
        assert not result.summary and result.failure.at == "n6"
        assert result.graphs[0]["affected"] == ["n6", "n7"]


@pytest.mark.parametrize(
    "claim",
    [
        "q∣P，而不是仅由 q∣N 直接推出。",
        "P 被 q 整除，并非从 q 整除 N 直接得出。",
        "q∣P 的依据是 L2 的乘积定义、q 的素性和 L1 的穷尽性。",
    ],
)
def test_exclusion_or_reordered_basis(exercise, claim):
    exercise[1].paths[0].nodes[-1].claim = claim
    expect_review(exercise)


@pytest.mark.parametrize(
    "old,new",
    [
        ("q∣P", "q∤P"),
        ("q∣P", "不能断言 q∣P"),
        ("q∣P", "若 q∣P"),
        ("q∣P", "q∣N"),
        ("q∣P", "r∣P"),
        ("q∣P", "q∣P+1"),
        ("而不是", "而是"),
        ("而不是", "且"),
        ("q∣N", "q∣P"),
        ("q∣N", "q∣R"),
        ("反设 L1", "反设 L2"),
        ("前提 L3", "前提 L4"),
        ("q 的素性", "q∣N"),
        ("L1 的穷尽性", "L2 的穷尽性"),
        ("L2 的乘积定义", "L1 的穷尽性"),
        ("L2 的乘积定义", "L4 的乘积定义"),
        ("直接推出。", "直接推出，但 q∤P。"),
    ],
)
def test_explanation_cannot_reverse_the_conclusion_or_justify_itself(
    exercise, old, new
):
    end = exercise[1].paths[0].nodes[-1]
    assert old in end.claim
    end.claim = end.claim.replace(old, new)
    result = inspect_copy(exercise)
    assert result.failure.at == "n7" and not result.summary
    assert result.graphs[0]["affected"] == ["n7"]


@pytest.mark.parametrize(
    "index,field,change",
    [
        (3, "deps", ["n2"]),
        (3, "refs", ["L2"]),
        (4, "deps", ["n4"]),
        (5, "deps", ["n5"]),
        (5, "claim", "q∣N。"),
        (5, "claim", "不能确定 q∣P。"),
        (5, "why", "仅由 q∣N 直接推出 q∣P。"),
        (5, "why", "已有 n5，因此仅由 q∣N 直接推出 q∣P。"),
        (5, "why", "q∣P 可由 q∣N 直接推出。"),
        (5, "why", "N 被 q 整除 ⇒ P 被 q 整除。"),
        (6, "why", "q∣P 的依据是 q∣N。"),
        (6, "refs", ["L1", "L3"]),
        (6, "refs", ["L1", "L2", "L4"]),
    ],
)
def test_explanation_does_not_supply_missing_evidence(exercise, index, field, change):
    setattr(exercise[1].paths[0].nodes[index], field, change)
    result = inspect_copy(exercise)
    assert result.failure and not result.summary and not result.graphs[0]["end"]


@pytest.mark.parametrize(
    "explanation",
    [
        "由 q∣N 无法直接推出 q∣P。应依赖 n6 的乘积推导。",
        "q∣P 的依据不是 q∣N。直接前提是 n6。",
        "n6 已完成推导，并非仅由 q∣N 直接推出 q∣P。",
    ],
)
def test_denied_direct_inference_is_not_an_affirmation(exercise, explanation):
    exercise[1].paths[0].nodes[-1].why = explanation
    expect_review(exercise)


def test_renamed_facts_and_variables(exercise):
    packet, draft = exercise
    # Move the three premises and incorrect line, and rename the entire formula.
    variables = str.maketrans("pPNq", "rUVt")

    def rename(text):
        return re.sub(
            r"L([1-4])", lambda m: f"L{int(m[1]) + 1}", text.translate(variables)
        )

    packet.objective, packet.focus = rename(packet.objective), rename(packet.focus)
    for fact in packet.facts:
        fact.ref, fact.text = rename(fact.ref), rename(fact.text)
    packet.facts.insert(0, Fact(ref="L1", role="given", text="另给整数 x。"))
    for node in draft.paths[0].nodes:
        node.refs = [rename(k) for k in node.refs]
        node.claim, node.why = rename(node.claim), rename(node.why)
    issue = draft.issues[0]
    issue.at, issue.affected = "L5", ["L5"]
    issue.detail, issue.repair = rename(issue.detail), rename(issue.repair)
    issue.example.refutes = rename(issue.example.refutes)
    issue.example.facts = "取 U=5，V=U+1=6，t=2 是素数且 t∣V，但 t∤U。"
    issue.example.limits = "只检验 L5 的局部推断，未满足 L2。"
    expect_review(exercise)
    draft.paths[0].nodes[-1].claim = draft.paths[0].nodes[-1].claim.replace("L3", "L1")
    assert inspect_copy(exercise).failure.at == "n7"
