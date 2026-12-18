"""Focused offline controls for proof notation. All inputs are in-memory examples."""

import pytest

from backend.proof import checks
from backend.proof.contracts import Draft
from backend.proof.expressions import integer_assignments, list_membership
from evaluation import proof_trial as trial


@pytest.fixture
def exercise():
    return trial.material("W4"), Draft.model_validate(trial.EXAMPLES["W4_draft"])


@pytest.mark.parametrize(
    "text",
    [
        "取 q=2，P=5，N=P+1=6。则 q=2 是素数，且 2∣6，但 2∤5。",
        "N=P+1=5+1=6，P=5，q=2。",
        "q＝2；N＝6＝1＋P；P＝5。",
        "P=5=6-1，q=2，N=P+1=6。",
        "P=5，N=2×3=6，q=2。",
        r"取 \(P = 5\)，\(N = P + 1 = 2 \times 3 = 6\)，q = 2。",
        r"取 $P=5$，$N=2\cdot3=6$，$q=2$。",
    ],
)
def test_consistent_witness(exercise, text):
    packet, draft = exercise
    draft.issues[0].example.facts = text
    result = checks.inspect(draft, packet, True)
    assert result.summary.math == "review" and result.summary.graph == "consistent"


@pytest.mark.parametrize(
    "text",
    [
        "P=5，N=P+2=6，q=2。",
        "P=5，N=P+1=5+2=6，q=2。",
        "P=5，N=P+1=6，q=2。则 q=3 是素数。",
        "P=5，N=P+1=6，N=9，q=2。",
        "P=5，N=R+1=6，q=2。",
        "P=5，N=P+1=7，q=2。",
        "P=5，N=P+1=6.2，q=2。",
        "P=5，N=P+1=6，q=2²。",
        "P=5，N=6=2/0，q=2。",
        "P=5，N=P+1==6，q=2。",
        "P=5，N=(1<<2)=6，q=2。",
        "P=5，N=6=f(5)，q=2。",
        "P=5，N=1000000000-994=6，q=2。",
        "P=5，N=P+1，q=2。",
        "P=5，NN=P+1=6，q=2。",
        "P=5，N=6 是素数，q=2。",
        "P=5，N=6，不取 q=2。",
        "P=1 4，N=15，q=3。",
    ],
)
def test_chain_requires_all_links(exercise, text):
    packet, draft = exercise
    draft.issues[0].example.facts = text
    result = checks.inspect(draft, packet, True)
    assert (result.failure.step, result.failure.at) == ("T6", "L4")
    assert result.summary is None


def test_recompute_chain_with_changed_symbols():
    for product in range(2, 42):
        for delta in (-1, 0, 1):
            for last in (-1, 0, 1):
                value = product + 1 + last
                name = "U", "V", "t"
                values, error = integer_assignments(
                    f"V=U+1={product + delta}+1={value}, t=3, U={product}", name
                )
                if delta == 0 and last == 0:
                    assert values == (product, product + 1, 3) and error is None
                else:
                    assert values is None and error


@pytest.mark.parametrize(
    "claim",
    [
        "q∈{p₁,…,pₖ}。",
        "故 q ∈ {p₁，p₂，…，pₖ}。",
        r"q \in \{p_1, \ldots, p_k\}",
        r"$q\in\left\{p_{1},\cdots,p_{k}\right\}$",
        r"\(q \in \{p_1, \dots, p_k\}\)",
        "q∈{p_1,...,p_k}。",
        "q∈{p₁、⋯、pₖ}。",
    ],
)
def test_list_notation_preserved(exercise, claim):
    packet, draft = exercise
    draft.paths[0].nodes[-2].claim = claim
    before = draft.model_dump_json()
    result = checks.inspect(draft, packet, True)
    assert result.summary.graph == "consistent" and draft.model_dump_json() == before


@pytest.mark.parametrize(
    "claim",
    [
        "q∉{p₁,…,pₖ}",
        r"q \notin \{p_1,\ldots,p_k\}",
        "不能推出 q∈{p₁,…,pₖ}",
        "若 q∈{p₁,…,pₖ}",
        "t∈{p₁,…,pₖ}",
        "q∈{p₁,…,rₖ}",
        "q∈{p₂,…,pₖ}",
        "q∈{p₁,…,pₙ}",
        "q∈{p₁⋯pₖ}",
        "q∈{p₁,…,pₖ+1}",
        "q∈{p₁,…,pₖ} 或 q=0",
    ],
)
def test_membership_cannot_be_assumed(exercise, claim):
    packet, draft = exercise
    draft.paths[0].nodes[-2].claim = claim
    assert not list_membership(claim, "q", "p")
    assert checks.inspect(draft, packet, True).failure


def test_set_requires_same_dependencies(exercise):
    packet, draft = exercise
    assert list_membership("t∈{r₁,…,rₖ}", "t", "r")
    node = draft.paths[0].nodes[-2]
    node.claim, node.deps, node.why = "q∈{p₁,…,pₖ}。", ["D"], "使用素性。"
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "E" and result.graphs[0]["affected"] == ["E", "F"]


@pytest.mark.parametrize(
    "claim",
    [
        "故在 L1、L2、L3 及素因子定义下可推出 q∣P；该结论不由 q∣N 直接推出。",
        "在 L1、L2、L3 下可得 q 整除 P。此结论不能仅从 q 整除 N 得到。",
        "P 被 q 整除。上述结论无法从 q∣N 直接得出。",
        r"因此 \(q \mid P\)。该结论不由 $q\mid N$ 直接推出。",
    ],
)
def test_target_with_explicit_source_disclaimer(exercise, claim):
    packet, draft = exercise
    n = draft.paths[0].nodes[-1]
    n.refs, n.claim = ["L1", "L2", "L3"], claim
    result = checks.inspect(draft, packet, True)
    assert result.summary.graph == "consistent"
    assert n.claim == claim


@pytest.mark.parametrize(
    "claim",
    [
        "q∣N；该结论不由 q∣P 直接推出。",
        "不能断言 q∣P；该结论不由 q∣N 直接推出。",
        "q∣P；该结论不由 q∣N 直接推出，但 q∤P。",
        "q∣P；由 q∣N 直接推出。",
        "q∣P 或者 q∣N。",
        "q∤P；该结论不由 q∣N 直接推出。",
        "在 L1、L4 下可推出 q∣P。",
        "在 L1、L9 下可推出 q∣P。",
        "在 L1 及未获准的定理下可推出 q∣P。",
        "若 q∣P，则 q∣P。",
    ],
)
def test_do_not_erase_a_contradiction_or_wrong_target(exercise, claim):
    packet, draft = exercise
    n = draft.paths[0].nodes[-1]
    n.refs, n.claim = ["L1", "L2", "L3"], claim
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "F" and not result.summary
