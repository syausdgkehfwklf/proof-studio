"""Offline T5–T7 regression. No workbench, credentials, database or model transport."""

import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend import db, models
from backend.proof import checks, providers, service, sources
from backend.proof.contracts import PRIMARY, Binding, Draft, Fact, Packet, Work
from backend.proof.diagnosis import integer_witness_problem, prime_product
from evaluation import proof_trial as trial


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("诊断回放不得读取密钥、连接数据库或调用模型")

    for module, name in (
        (db, "connect"),
        (db, "secret"),
        (models, "remote_chat"),
        (providers, "request_analysis"),
        (trial, "_remote"),
    ):
        monkeypatch.setattr(module, name, forbidden)


@pytest.fixture
def exercise():
    return trial.material("W4"), Draft.model_validate(trial.EXAMPLES["W4_draft"])


def review(
    monkeypatch, packet, content, local=True, *, provider=PRIMARY, trigger="primary"
):
    # Exercise actual ingestion, inspection, failure isolation and the teacher receipt.
    binding = Binding.model_validate(
        trial.EXAMPLES["W2_binding"] | {"providers": [provider]}
    )
    task = SimpleNamespace(
        binding=binding, work=Work(packet=packet, exercise="offline", local_goal=local)
    )
    monkeypatch.setattr(
        sources.course_search, "retrieve", lambda *a, **kw: {"status": "missing"}
    )
    answer = providers.Answer(provider, trigger, "done", content)
    monkeypatch.setattr(providers, "request_analysis", lambda *args: answer)
    evidence = sources.read_source(task)
    assert evidence.packet == packet
    return service.review(task, evidence, 0)


@pytest.mark.parametrize(
    "batch,digest,expected",
    [
        (
            trial.series(),
            "6535cf17df41e7a524383e402ab1054e4162a224b2d0035fdd16b4f7f2438e81",
            ["review", "partial:T7:n2", "clarify:T6:L2", "partial:T5:a1", "truncated"],
        ),
        (
            trial.series(v2=True),
            "89828c2814f3ff3f85f35338d027accfc43e850f4e51d0cb836e8314a38c35f3",
            ["review", "review", "review", "partial:T6:L4"],
        ),
        (
            trial.series(v3=True),
            "aded4d55ef71551230356420c1e60b52c9bdd9ec516d3c94e57ca0cb4eee84ff",
            ["partial:T7:n1"],
        ),
        (
            trial.series(v4=True),
            "f86aa23591ba36392fa744adb99e4e51ce839b477f01bf15af98903d8dc0264d",
            ["review"],
        ),
    ],
    ids=["v1", "v2", "v3", "v4"],
)
def test_four_archives_through_current_checker(monkeypatch, batch, digest, expected):
    """Replay all complete responses in memory. A truncation is never a passing proof."""
    files = sorted(batch.results.glob("*.json"))
    assert len(files) == len(expected)
    for path, outcome in zip(files, expected, strict=True):
        row = json.loads(path.read_bytes())
        if not row.get("answer"):
            assert row["status"] == outcome == "truncated"
            continue
        prompt = row.get("prompt_version", batch.prompt)
        monkeypatch.setattr(providers, "PROMPT_VERSION", prompt)
        receipt, report, graphs = review(
            monkeypatch,
            trial.material(row["case"]),
            row["answer"],
            row["case"] != "W3",
            provider=row["provider"],
            trigger=row["trigger_name"],
        )
        assert report.verification == "待核验"
        if report.resume:
            assert (
                f"{receipt.outcome}:{report.resume.step}:{report.resume.at}" == outcome
            )
            if receipt.outcome == "clarify":
                (analysis,) = report.analyses
                assert (
                    analysis.checks.math == "incomplete"
                    and analysis.checks.graph == "partial"
                )
            else:
                assert not report.analyses and all(g["end"] is None for g in graphs)
        else:
            assert receipt.outcome == outcome == "review"
            (analysis,) = report.analyses
            assert analysis.prompt == prompt
            assert (
                analysis.checks.graph == "consistent"
                and analysis.checks.math == "review"
            )
        if batch.results == trial.V4_RESULTS:
            assert row["outcome"] == "partial" and report.resume is None
            draft = Draft.model_validate_json(row["answer"])
            assert report.analyses[0].draft == draft
            assert graphs[0]["end"] == "n7" and len(draft.paths[0].nodes) == 7
            assert graphs[0]["predecessors"] == {
                n.id: n.deps for n in draft.paths[0].nodes
            }
            assert any(
                all(x in t for x in ("n7", "q∣P", "q∣N", "why")) for t in report.notes
            )
            assert "q∣P" not in receipt.model_dump_json()
    assert sha256(b"".join(f.read_bytes() for f in files)).hexdigest() == digest


def test_bounded_implications(exercise):
    # 6,272 witnesses. Compare the checker with exact integer multiplication.
    _, draft = exercise
    example = draft.issues[0].example
    for a in range(1, 9):
        for b in range(1, 9):
            for power, suffix in ((1, ""), (2, "²")):
                statement = f"任意整数 x，若 {a}∣x 则 {b}∣x{suffix}。"
                for x in range(-24, 25):
                    example.facts = f"x={x}。"
                    y = x**power
                    expected = (x // a) * a == x and (y // b) * b != y
                    assert (
                        integer_witness_problem(statement, example) is None
                    ) == expected


def test_bounded_prime_witnesses(exercise):
    # 3,776 local triples. Compute primes by eliminating multiples independently.
    packet, draft = exercise
    rule = prime_product(packet)
    example = draft.issues[0].example
    primes = set(range(2, 65))
    for k in range(2, 9):
        primes.difference_update(range(k * k, 65, k))
    for product in range(2, 61):
        for q in range(1, 65):
            example.facts = f"P={product}，N={product + 1}，q={q}。"
            expected = q in primes and product + 1 in range(q, 62, q)
            assert (rule.example_problem(example) is None) == expected


@pytest.mark.parametrize("case", ["W1", "W2", "W3", "W4"])
def test_archived_teacher_review(monkeypatch, case):
    row = json.loads(
        (trial.RETEST_RESULTS / f"{case}-{PRIMARY}.json").read_text("utf8")
    )
    monkeypatch.setattr(providers, "PROMPT_VERSION", row["prompt_version"])
    receipt, report, graphs = review(
        monkeypatch, trial.material(case), row["answer"], case != "W3"
    )
    assert receipt.outcome == row["outcome"]
    assert report.verification == "待核验"
    if case == "W4":
        assert receipt.outcome == "partial" and not report.analyses and not graphs
        assert (report.resume.step, report.resume.at) == ("T6", "L4")
        assert all(
            t in report.resume.reason for t in ("L1", "L2", "L3", "q∣P", "列表归属")
        )
        assert any("反设 L1" in text for text in report.notes)
        assert any("q∤P" in text for text in report.notes)
        assert row["resume"]["at"] is None  # historical observation is untouched
    else:
        assert receipt.outcome == "review" and report.resume is None
        assert report.analyses[0].prompt == "proof-prompt/2"
        assert report.analyses[0].checks.graph == "consistent" and graphs[0]["end"]


def test_third_round_graph_only_correction(monkeypatch):
    packet = trial.material("W4")
    record = trial.W4_RESULTS / f"W4-{PRIMARY}.json"
    archived = record.read_bytes()
    row = json.loads(archived)
    monkeypatch.setattr(providers, "PROMPT_VERSION", row["prompt_version"])
    receipt, report, graphs = review(monkeypatch, packet, row["answer"])
    assert receipt.outcome == "partial" and not report.analyses
    assert (row["resume"]["step"], row["resume"]["at"]) == ("T6", "L4")
    assert (report.resume.step, report.resume.at) == ("T7", "n1")
    assert any("已复算相邻整数" in text for text in report.notes)
    assert any("n2 · L3 缺少直接前提" in text and "L2" in text for text in report.notes)
    assert any("n3 · L2 缺少直接前提" in text and "L1" in text for text in report.notes)
    assert not any("结论中的整除关系与目标不一致" in t for t in report.notes)
    assert graphs[0]["end"] is None and not graphs[0]["predecessors"]

    # Offline control: only fix graph metadata and order. No claim, explanation,
    # quotation, diagnosis, example, or teaching content may be rewritten.
    original = Draft.model_validate_json(row["answer"])
    control = original.model_copy(deep=True)
    path = control.paths[0]
    h, factor, definition, *rest = path.nodes
    h.kind = "assume"
    definition.deps, factor.deps = [h.id], [definition.id]
    path.nodes = [h, definition, factor, *rest]
    for n in path.nodes:
        n.scope = [h.id]

    def immutable(d):
        return {
            n.id: n.model_dump(exclude={"kind", "deps", "scope"})
            for n in d.paths[0].nodes
        }

    assert immutable(control) == immutable(original)
    assert control.issues == original.issues and control.teaching == original.teaching
    receipt, report, graphs = review(monkeypatch, packet, control.model_dump_json())
    assert receipt.outcome == "review" and report.resume is None
    assert (
        report.verification == "待核验"
        and report.analyses[0].checks.graph == "consistent"
    )
    assert report.analyses[0].draft == control and graphs[0]["end"] == "n7"
    assert record.read_bytes() == archived


def test_teacher_receives_candidate_only(monkeypatch, exercise):
    packet, draft = exercise
    receipt, report, graphs = review(monkeypatch, packet, draft.model_dump_json())
    assert receipt.outcome == "review" and report.resume is None
    assert (
        report.verification == "待核验"
        and report.analyses[0].prompt == "proof-prompt/4"
    )
    assert (
        report.analyses[0].draft == draft and report.analyses[0].checks.math == "review"
    )
    assert graphs[0]["end"] == "F" and graphs[0]["predecessors"]["E"] == ["A", "D"]
    assert any("仅检验 L4" in t and "未满足 L1" in t for t in report.notes)
    assert any("修正路径已关联反设 L1" in t for t in report.notes)
    assert "q∣P" not in receipt.model_dump_json()


def test_other_symbols_and_line_numbers(exercise):
    packet, draft = exercise
    # Introduce an unrelated given first. The original labels are no longer applicable.
    rename = str.maketrans("pPNq", "rUVt")
    refs = {f"L{i}": f"L{i + 1}" for i in range(1, 5)}
    packet.objective = packet.objective.translate(rename).replace("∣", "|")
    packet.focus = "只核对 L5。"
    for f in packet.facts:
        f.ref, f.text = refs[f.ref], f.text.translate(rename)
    packet.facts.insert(0, Fact(ref="L1", role="given", text="整数 a 满足 a>0。"))
    for n in draft.paths[0].nodes:
        n.refs = [refs[k] for k in n.refs]
        n.claim, n.why = n.claim.translate(rename), n.why.translate(rename)
    draft.paths[0].nodes[-2].claim = "存在 i∈{1,…,k}，使 t=r_i。"
    draft.paths[0].nodes[-1].claim = "因此 t 整除 U。"
    i = draft.issues[0]
    i.at, i.affected = "L5", ["L5"]
    i.detail = "不能从 t∣V 直接推出 t∣U。"
    i.example.facts = "U=20, V=21, t=7。7∣21 且 7∤20。"
    i.example.refutes = "只凭 t 是 V 的素因子即可推出 t∣U。"
    result = checks.inspect(draft, packet, True)
    assert result.summary.graph == "consistent"
    assert any("L5 的修正路径已关联反设 L2" in t for t in result.notes)
    draft.paths[0].nodes[-2].deps = ["D"]
    draft.paths[0].nodes[-2].why = "由素性可知。"
    assert "反设 L2" in checks.inspect(draft, packet, True).failure.reason


@pytest.mark.parametrize("missing", ["A", "D"])
def test_name_drop_is_not_a_direct_premise(exercise, missing):
    packet, draft = exercise
    member = draft.paths[0].nodes[-2]
    member.deps.remove(missing)
    member.why, member.refs = "据题设可得。", ["L1", "L3"]
    result = checks.inspect(draft, packet, True)
    assert (result.failure.step, result.failure.at) == ("T6", "E")
    assert "列表归属" in result.failure.reason and result.summary is None
    assert result.graphs[0]["affected"] == ["E", "F"]
    assert set(result.graphs[0]["predecessors"]) == {"A", "B", "D"}


@pytest.mark.parametrize(
    "subject",
    [
        "q 不在列表中。",
        "不能推出 q=pᵢ。",
        "r=pᵢ。",
        "q=pᵢ+1。",
        "q 是素数。",
        "q∣N。",
    ],
)
def test_membership_is_a_positive_inference(exercise, subject):
    packet, draft = exercise
    draft.paths[0].nodes[-2].claim = subject
    result = checks.inspect(draft, packet, True)
    assert result.failure and "列表归属" in result.failure.reason
    assert result.graphs[0]["end"] is None


@pytest.mark.parametrize(
    "claim", ["q∤P。", "不能得出 q∣P。", "q∤P，不能推出 q∣P。", "已修正。"]
)
def test_endpoint_must_establish_the_target(exercise, claim):
    packet, draft = exercise
    draft.paths[0].nodes[-1].claim = claim
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "F" and not result.summary


def test_scope_is_not_optional(exercise):
    packet, draft = exercise
    path = draft.paths[0]
    path.nodes[0].kind = "given"
    for node in path.nodes:
        node.scope = []
    result = checks.inspect(draft, packet, True)
    assert (result.failure.step, result.failure.at) == ("T7", "A")
    assert result.graphs[0]["predecessors"] == {}


def test_discharge_only_after_complete_reductio(exercise):
    packet, draft = exercise
    assert checks.inspect(draft, packet, False).failure.step == "T7"
    end = draft.paths[0].nodes[-1]
    end.scope, end.closes = [], ["A"]
    result = checks.inspect(draft, packet, True)
    assert "反设 L1" in result.failure.reason and not result.summary


def test_no_assumed_exhaustiveness(exercise):
    packet, draft = exercise
    fact = packet.facts[0]
    fact.text = "反设 p₁,…,pₖ 是部分素数，k≥1。"
    draft.paths[0].nodes[0].claim = fact.text
    result = checks.inspect(draft, packet, True)
    assert "未能从题设确认" in result.failure.reason
    assert not any("未满足 L1" in t for t in result.notes)


def test_repair_requires_product_not_just_transitive_reachability(exercise):
    packet, draft = exercise
    last = draft.paths[0].nodes[-1]
    last.why, last.deps = "根据列表归属。", ["E"]
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "F" and "乘积定义" in result.failure.reason


def test_diagnosis_may_describe_the_opposite_but_cannot_substitute_it(exercise):
    packet, draft = exercise
    issue = draft.issues[0]
    issue.detail += "用 L2 与 L3 得 q∤P，与穷尽反设所推出的结论矛盾。"
    issue.example = None
    assert checks.inspect(draft, packet, True).summary.math == "review"
    issue.repair = "应改为 q∤P。"
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "L4" and "相反结论" in result.failure.reason


@pytest.mark.parametrize(
    "facts",
    [
        "P=14，N=16，q=2。",
        "P=14，N=15，q=15。",
        "P=14，N=15，q=7。",
        "P=14，N=15，q=1。",
        "P=14，N=15，q=3，q=5。",
        "N=P+1，所以 q∤P。",
    ],
)
def test_recompute_witness_even_without_written_arithmetic(exercise, facts):
    packet, draft = exercise
    draft.issues[0].example.facts = facts
    result = checks.inspect(draft, packet, True)
    assert (
        result.failure.step == "T6" and result.failure.at == "L4" and not result.summary
    )


@pytest.mark.parametrize("at", [None, "L4"])
def test_removing_path_does_not_make_a_local_witness_global(exercise, at):
    packet, draft = exercise
    draft.paths, draft.teaching = [], []
    draft.issues[0].kind, draft.issues[0].at = "false", at
    result = checks.inspect(draft, packet, True)
    assert result.failure.step == "T6" and "穷尽" in result.failure.reason


def test_unfinished_local_repair_is_not_a_global_counterexample(exercise):
    packet, draft = exercise
    draft.paths, draft.teaching = [], []
    result = checks.inspect(draft, packet, True)
    assert result.summary.math == "incomplete" and result.summary.graph == "none"


def test_true_counterexample_to_a_different_goal(exercise):
    _, draft = exercise
    goal = "任意整数 n，若 2∣n 则 4∣n。"
    packet = Packet(
        objective=goal,
        focus="检查命题",
        allowed_rules=[],
        facts=[Fact(ref="L1", role="goal", text=goal)],
    )
    draft.case, draft.paths, draft.teaching = "statement", [], []
    issue = draft.issues[0]
    issue.kind, issue.at, issue.affected = "false", "L1", ["L1"]
    issue.detail, issue.repair = "偶数未必被 4 整除。", "请改正结论。"
    issue.example.facts = "取 n=6，2∣6 且 4∤6。"
    issue.example.refutes, issue.example.limits = goal, "该值满足前件并违反结论。"
    result = checks.inspect(draft, packet)
    assert result.summary.math == "counterexample" and result.summary.graph == "none"
    issue.at = None
    assert checks.inspect(draft, packet).failure.step == "T6"


def test_do_not_apply_prime_list_rule_to_unrelated_goals(exercise):
    packet, _ = exercise
    packet.objective = "证明 q∤P。"
    assert prime_product(packet) is None
    assert prime_product(trial.material("W3")) is None


@pytest.mark.parametrize(
    ("witness", "message"),
    [
        ("仅由条件推导相反结论。", "具体整数"),
        ("取 n=5。", "不满足题设"),
        ("取 n=6。", "仍满足原结论"),
        ("取 n=−12。", "仍满足原结论"),
    ],
)
def test_counterexample_requires_a_witness_meeting_all_premises(
    exercise, witness, message
):
    packet = trial.material("W3")
    _, draft = exercise
    draft.case, draft.paths, draft.teaching = "statement", [], []
    issue = draft.issues[0]
    issue.kind, issue.at, issue.affected = "false", "L1", ["L1"]
    issue.detail, issue.repair = "提出反例。", "请核对原命题。"
    issue.example.facts, issue.example.refutes = witness, packet.objective
    issue.example.limits = "只针对全称断言。"
    result = checks.inspect(draft, packet)
    assert result.failure.at == "L1" and message in result.failure.reason
    assert not result.summary


def test_local_witness_cannot_claim_to_refute_the_theorem(exercise):
    packet, draft = exercise
    draft.issues[0].example.limits = "此反例否定了原命题。"
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "L4" and "适用范围" in result.failure.reason


def test_correct_edges_cannot_reinstate_wrong_reason(exercise):
    packet, draft = exercise
    draft.paths[0].nodes[-1].why = packet.facts[-1].text
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "F" and "重复 L4" in result.failure.reason


def test_indirect_product_expansion_and_opposing_lemma(exercise):
    packet, draft = exercise
    path = draft.paths[0]
    a, b, d, e, f = path.nodes
    prime = e.model_copy(
        update={
            "id": "Q",
            "claim": "q 为素数。",
            "deps": ["D"],
            "why": "由素因子定义。",
        }
    )
    e.claim, e.deps, e.why = "q=pᵢ。", ["A", "Q"], "使用穷尽性和素性。"
    product = e.model_copy(
        update={
            "id": "M",
            "claim": "P=qM，其中 M 为整数。",
            "deps": ["B", "E"],
            "why": "分离列表中等于 q 的一项，余下空积取 1。",
        }
    )
    f.why, f.deps = "按整除定义。", ["M"]
    path.nodes = [a, b, d, prime, e, product, f]
    assert checks.inspect(draft, packet, True).summary.graph == "consistent"
    product.claim = "q∤P。"
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "M" and result.graphs[0]["affected"] == ["M", "F"]


def test_explicit_local_scope_beyond_prime_products():
    packet = Packet(
        objective="在给定的反设下，核对 3∣m。",
        focus="只核对本步。",
        allowed_rules=[],
        facts=[
            Fact(ref="L1", role="given", text="反设 m=6。"),
            Fact(ref="L2", role="line", text="因 m=3×2，故 3∣m。"),
        ],
    )
    draft = Draft.model_validate(
        {
            "case": "existing",
            "issues": [],
            "teaching": [],
            "paths": [
                {
                    "id": "local",
                    "method": "整除定义",
                    "end": "result",
                    "nodes": [
                        {
                            "id": "H",
                            "kind": "assume",
                            "claim": "反设 m=6。",
                            "why": "题设反设。",
                            "deps": [],
                            "refs": ["L1"],
                            "scope": ["H"],
                            "closes": [],
                            "origin": "教师原始内容",
                        },
                        {
                            "id": "result",
                            "kind": "conclude",
                            "claim": "因 m=3×2，故 3∣m。",
                            "why": "按整除定义。",
                            "deps": ["H"],
                            "refs": ["L2"],
                            "scope": ["H"],
                            "closes": [],
                            "origin": "教师原始内容",
                        },
                    ],
                }
            ],
        }
    )
    assert checks.inspect(draft, packet, True).summary.graph == "consistent"
    node = draft.paths[0].nodes[0]
    node.claim, node.origin = "反设 m=9。", "大模型自主生成内容"
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "result" and "题设反设 L1" in result.failure.reason


def test_original_false_verdict_cannot_be_laundered_by_changing_label(exercise):
    packet, _ = exercise
    row = json.loads((trial.RETEST_RESULTS / f"W4-{PRIMARY}.json").read_text("utf8"))
    draft = Draft.model_validate_json(row["answer"])
    issue = draft.issues[0]
    issue.kind, issue.repair, issue.example = "invalid", "另找独立依据。", None
    draft.paths[0].nodes[-1].refs.remove("L4")
    result = checks.inspect(draft, packet, True)
    assert result.failure.at == "n1" and "反设" in result.failure.reason
    assert not result.summary and result.graphs[0]["end"] is None
