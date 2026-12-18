"""The 2.1.14 experiment must fail closed, never using a real service in tests."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest

from backend.proof import checks
from backend.proof.contracts import BACKUP, PRIMARY, Draft, decode
from backend.proof.ingest import parse_candidate
from evaluation import proof_trial as trial


def test_five_requests_only(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "GUARDS", tmp_path / "guard")
    assert trial.SCHEDULE == (
        ("W1", PRIMARY),
        ("W2", PRIMARY),
        ("W2", BACKUP),
        ("W3", PRIMARY),
        ("W4", PRIMARY),
    )
    sent = []

    def timeout(config, system, body, deadline, *, metrics):
        sent.append(config["id"])
        metrics.update(total=55, secret="never write this", reasoning_content="private")
        raise TimeoutError

    monkeypatch.setattr(trial, "_remote", timeout)
    for case, mid in trial.SCHEDULE:
        config = {
            "id": mid,
            "model": "fake",
            "max_tokens": 8192,
            "fallback": None,
            "provider": "deepseek" if mid == PRIMARY else "qianwenai",
            "thinking": True,
            "temperature": 0.2,
        }
        blocks = trial.providers.original_prompts()
        system = blocks[0] if mid == PRIMARY else "\n\n".join(blocks)
        body = trial.material(case).model_dump_json()
        log = {}
        with pytest.raises(TimeoutError):
            trial.send_once(case, mid, config, system, body, 60, {}, log)
        assert log["metrics"] == {"total": 55}
        with pytest.raises(FileExistsError):
            trial.send_once(case, mid, config, system, body, 60, {}, log)
    assert sent == [PRIMARY, PRIMARY, BACKUP, PRIMARY, PRIMARY]
    assert len(list(trial.GUARDS.glob("*.lock"))) == 5


def test_unauthorized_packet():
    base, extra = trial.providers.original_prompts()
    packet = trial.material("W2")
    body = packet.model_dump_json()
    for case, mid, system, text in [
        ("W1", BACKUP, base, body),
        ("W2", BACKUP, base, body),
        ("W2", PRIMARY, base + extra, body),
        ("W2", PRIMARY, base, body + "{}"),
        ("W2", PRIMARY, base, body.replace("L1", "K1")),
        ("W2", PRIMARY, base, body.replace("给定", "未给定")),
    ]:
        with pytest.raises(ValueError):
            trial.check_payload(case, mid, system, text)
    with pytest.raises(ValueError):
        trial.claim("W4", BACKUP, "unapproved")


def test_changed_material(monkeypatch):
    packet = deepcopy(trial.EXAMPLES["W2_packet"])
    packet["facts"][0]["text"] += "附加信息"
    monkeypatch.setitem(trial.EXAMPLES, "W2_packet", packet)
    with pytest.raises(ValueError):
        trial.material("W2")


def saved(case, mid=PRIMARY):
    return json.loads((trial.RESULTS / f"{case}-{mid}.json").read_text("utf8"))


def test_recorded_run_is_sealed(monkeypatch):
    monkeypatch.setattr(trial, "settings", lambda: pytest.fail("must not look up keys"))
    monkeypatch.setattr(trial, "_remote", lambda *a, **kw: pytest.fail("must not send"))
    # Refuse any live execution in regression tests. Check both safeguards directly.
    for case, mid in trial.SCHEDULE:
        assert trial.trial(0, case, mid, "live") is None
        row = saved(case, mid)
        base, extra = trial.providers.original_prompts()
        system = base if mid == PRIMARY else base + "\n\n" + extra
        assert row["prompt_sha256"] == trial.check_payload(
            case, mid, system, trial.material(case).model_dump_json()
        )
        assert row["metrics"]["total"] == row["tokens"]
        assert row["metrics"]["input"] + row["metrics"]["output"] == row["tokens"]
    cut = saved("W4")
    assert (
        cut["status"] == "truncated"
        and "answer" not in cut
        and cut["resume"]["step"] == "T4"
    )


@pytest.mark.parametrize(
    ("case", "mid", "point"),
    [
        ("W1", PRIMARY, None),
        ("W2", PRIMARY, "n2"),
        ("W3", PRIMARY, "a1"),
        ("W2", BACKUP, None),
    ],
)
def test_authentic_replay(case, mid, point):
    row = saved(case, mid)
    packet = trial.material(case)
    draft, notes = parse_candidate(row["answer"], packet)
    assert bool(notes) == (mid == PRIMARY)
    raw = decode(row["answer"])
    assert draft.case == raw["case"]
    for saved_path, path in zip(raw["paths"], draft.paths, strict=True):
        for old, n in zip(saved_path["nodes"], path.nodes, strict=True):
            for key in ("id", "claim", "why", "deps", "kind", "scope", "closes"):
                assert getattr(n, key) == old[key]
    assessment = checks.inspect(draft, packet, local_goal=case != "W3")
    if point:
        assert assessment.failure.at == point and not assessment.summary
    else:
        assert not assessment.failure
    if case == "W1":
        assert draft.case == "gap" and any("可选展开" in s for s in assessment.notes)
        assert draft.paths[0].nodes[3].refs == ["L4"]
    if mid == BACKUP:
        assert any(i.kind == "ambiguous" and i.at == "L2" for i in draft.issues)


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "原文 L5"},
        {"origin": "原文 L4。已人工核验"},
        {"origin": False},
        {"claim": "已经改写。"},
        {"deps": ["A1"]},
        {"refs": ["L1", "L3", "L4", "L5"]},
        {"refs": ["L1", "L3", "L4", "L4"]},
        {"permission": "publish"},
    ],
)
def test_refuse_unsafe_origin_repair(change):
    data = decode(saved("W1")["answer"])
    data["paths"][0]["nodes"][3].update(change)
    with pytest.raises(ValueError):
        parse_candidate(json.dumps(data), trial.material("W1"))


def test_prompt_versions_and_strict_wire():
    before, extra = trial.providers.original_prompts()
    updated, supplement = trial.providers.prompts()
    assert updated.startswith(before) and extra == supplement
    assert "任何节点的 refs 都不得引用它" in updated and "常规代入" in updated
    with pytest.raises(ValueError):
        Draft.model_validate(decode(saved("W1")["answer"]))
    assert trial.providers.PROMPT_VERSION == "proof-prompt/4"
    previous, _ = trial.providers.prompts("proof-prompt/2")
    third, _ = trial.providers.prompts("proof-prompt/3")
    assert third == previous + "\n\n" + trial.providers.output_rules(3)
    assert "不得用相反结论替代本次目标" in third
    assert updated == previous + "\n\n" + trial.providers.output_rules(4)
    assert (
        "反设也要逐字引用为 assume" in updated and "把相反结论当作修正目标" in updated
    )
    with pytest.raises(RuntimeError):
        trial.providers.prompts("proof-prompt/5")


def test_retest_budget_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "RETEST_GUARDS", tmp_path / "round2")
    monkeypatch.setattr(trial, "RETEST_RESULTS", tmp_path / "results")
    monkeypatch.setattr(trial, "GUARDS", tmp_path / "round1")
    sent = []

    def offline(config, system, body, deadline, *, metrics):
        sent.append(config["id"])
        raise TimeoutError

    monkeypatch.setattr(trial, "_remote", offline)
    config = {
        "id": PRIMARY,
        "provider": "deepseek",
        "model": "fake",
        "thinking": True,
        "fallback": None,
        "max_tokens": 8192,
    }
    assert trial.RETEST == tuple((f"W{i}", PRIMARY) for i in range(1, 5))
    base = trial.providers.prompts("proof-prompt/2")[0]
    for case, mid in trial.RETEST:
        body = trial.material(case).model_dump_json()
        for wrong_mid, system in [
            (BACKUP, base),
            (PRIMARY, trial.providers.original_prompts()[0]),
            (PRIMARY, trial.providers.prompts()[0]),
        ]:
            with pytest.raises(ValueError):
                trial.send_once(
                    case, wrong_mid, config, system, body, 0, {}, {}, v2=True
                )
        with pytest.raises(TimeoutError):
            trial.send_once(case, mid, config, base, body, 0, {}, {}, v2=True)
        with pytest.raises(FileExistsError):
            trial.send_once(case, mid, config, base, body, 0, {}, {}, v2=True)
    assert not trial.GUARDS.exists()
    assert sent == [PRIMARY] * 4
    assert len(list(trial.RETEST_GUARDS.glob("*.lock"))) == 4
    with pytest.raises(ValueError):
        trial.claim("W2", BACKUP, "invalid", v2=True)
    with pytest.raises(ValueError):
        trial.claim("W5", PRIMARY, "invalid", v2=True)


@pytest.mark.parametrize(("edition", "prefix"), [(3, "W4"), (4, "V4")])
def test_w4_followup_single_budget(tmp_path, monkeypatch, edition, prefix):
    rounds = {f"v{edition}": True}
    monkeypatch.setattr(trial, f"{prefix}_GUARDS", tmp_path / "guards")
    monkeypatch.setattr(trial, f"{prefix}_RESULTS", tmp_path / "results")
    batch = trial.series(**rounds)
    seen = []

    def offline(config, system, body, deadline, *, metrics):
        seen.append(config["id"])
        raise TimeoutError

    monkeypatch.setattr(trial, "_remote", offline)
    cfg = {
        "id": PRIMARY,
        "model": "deepseek-flash",
        "endpoint": "https://api.deepseek.com",
        "provider": "deepseek",
        "max_tokens": 8192,
        "thinking": True,
        "fallback": None,
        "key_cipher": "dummy",
    }
    base, extra = trial.providers.prompts(f"proof-prompt/{edition}")
    other = 3 if edition == 4 else 4
    body = trial.material("W4").model_dump_json()
    assert batch.schedule == (("W4", PRIMARY),)
    assert batch.edition == edition
    with pytest.raises(ValueError):
        trial.series(v2=True, **rounds)
    with pytest.raises(ValueError):
        trial.series(v3=True, v4=True)
    for case, mid, text, data in [
        ("W1", PRIMARY, base, body),
        ("W4", BACKUP, base, body),
        ("W4", PRIMARY, base + extra, body),
        ("W4", PRIMARY, trial.providers.prompts("proof-prompt/2")[0], body),
        (
            "W4",
            PRIMARY,
            trial.providers.prompts(f"proof-prompt/{other}")[0],
            body,
        ),
        ("W4", PRIMARY, base, trial.material("W2").model_dump_json()),
        ("W4", PRIMARY, base, body + "历史答案"),
    ]:
        with pytest.raises(ValueError):
            trial.send_once(case, mid, cfg, text, data, 60, {}, {}, **rounds)
    for item in ({"max_tokens": 8193}, {"thinking": False}, {"fallback": BACKUP}):
        with pytest.raises(ValueError):
            trial.send_once("W4", PRIMARY, cfg | item, base, body, 60, {}, {}, **rounds)
    assert not seen and not batch.guards.exists()
    with pytest.raises(TimeoutError):
        trial.send_once("W4", PRIMARY, cfg, base, body, 60, {}, {}, **rounds)
    with pytest.raises(FileExistsError):
        trial.send_once("W4", PRIMARY, cfg, base, body, 60, {}, {}, **rounds)
    assert seen == [PRIMARY]
    (lock,) = batch.guards.glob("*.lock")
    assert lock.read_text("ascii") == batch.payload
    monkeypatch.setattr(
        trial, "settings", lambda *args: pytest.fail("应在读取配置前停止")
    )
    trial.execute("live", **rounds)


def test_w4_followup_original_record():
    # Assert what actually happened, independently of later validator changes.
    (record,) = trial.W4_RESULTS.glob("*.json")
    (lock,) = trial.W4_GUARDS.glob("*.lock")
    assert record.stem == lock.stem == f"W4-{PRIMARY}"
    assert sha256(record.read_bytes()).hexdigest() == (
        "aded4d55ef71551230356420c1e60b52c9bdd9ec516d3c94e57ca0cb4eee84ff"
    )
    row = json.loads(record.read_text("utf8"))
    assert row["case"] == "W4" and row["provider"] == PRIMARY
    assert (
        row["prompt_version"] == "proof-prompt/3" and row["trigger_name"] == "primary"
    )
    system = trial.providers.prompts(row["prompt_version"])[0]
    body = trial.material("W4").model_dump_json()
    digest = trial.check_payload("W4", PRIMARY, system, body, v3=True)
    assert digest == lock.read_text("ascii") == row["prompt_sha256"]
    assert row["options"] == saved("W4")["options"]
    usage = row["metrics"]
    assert usage["finish"] == "stop" and usage["returned_model"] == row["model"]
    assert row["tokens"] == usage["total"] == usage["input"] + usage["output"]
    assert row["outcome"] == "partial" and not row["accepted"]
    assert (row["resume"]["step"], row["resume"]["at"]) == ("T6", "L4")
    draft = Draft.model_validate(decode(row["answer"]))
    (issue,) = draft.issues
    assert (draft.case, issue.kind, issue.at) == ("error", "invalid", "L4")
    assert "N=P+1=6" in issue.example.facts and "不满足 L1" in issue.example.limits
    nodes = {n.id: n for n in draft.paths[0].nodes}
    assert nodes["n1"].kind == "given" and nodes["n1"].refs == ["L1"]
    assert all(not n.scope and "L4" not in n.refs for n in nodes.values())
    assert set(nodes["n5"].deps) == {"n1", "n4"}
    assert set(nodes["n6"].deps) >= {"n3", "n5"} and nodes["n6"].claim == "q∣P。"


def test_w4_fourth_round_record():
    batch = trial.series(v4=True)
    (record,) = batch.results.glob("*.json")
    (lock,) = batch.guards.glob("*.lock")
    assert record.stem == lock.stem == f"W4-{PRIMARY}"
    assert sha256(record.read_bytes()).hexdigest() == (
        "f86aa23591ba36392fa744adb99e4e51ce839b477f01bf15af98903d8dc0264d"
    )
    row = json.loads(record.read_text("utf8"))
    assert row["provider"] == PRIMARY and row["prompt_version"] == batch.prompt
    assert row["case"] == "W4" and row["trigger_name"] == "primary"
    system = trial.providers.prompts(batch.prompt)[0]
    packet = trial.material("W4")
    digest = trial.check_payload(
        "W4", PRIMARY, system, packet.model_dump_json(), v4=True
    )
    assert lock.read_text("ascii") == digest == row["prompt_sha256"]
    assert row["options"] == saved("W4")["options"]
    metrics = row["metrics"]
    assert metrics["finish"] == "stop" and metrics["returned_model"] == row["model"]
    assert row["tokens"] == metrics["input"] + metrics["output"] == metrics["total"]
    assert row["outcome"] == "partial" and not row["accepted"]
    assert (row["resume"]["step"], row["resume"]["at"]) == ("T6", "L4")
    original = Draft.model_validate(decode(row["answer"]))
    assert parse_candidate(row["answer"], packet) == (original, [])
    (issue,) = original.issues
    assert (original.case, issue.kind, issue.at) == ("error", "invalid", "L4")
    assert "不满足 L1" in issue.example.limits
    assert "P=3" in issue.example.facts and "N=P+1=4" in issue.example.facts
    assert "q=2" in issue.example.facts and 4 % 2 == 0 and 3 % 2 != 0


def test_w4_fourth_round_graph_and_wording_control():
    # Compare a separate wording-only control. Never substitute it for the live result.
    (record,) = trial.V4_RESULTS.glob("*.json")
    source = record.read_bytes()
    original = Draft.model_validate_json(json.loads(source)["answer"])
    (path,) = original.paths
    assert path.end == "n7" and path.nodes[0].kind == "assume"
    assert all(
        n.scope == ["n1"] and not n.closes and "L4" not in n.refs for n in path.nodes
    )
    deps = {n.id: n.deps for n in path.nodes}
    assert deps == {
        "n1": [],
        "n2": ["n1"],
        "n3": ["n2"],
        "n4": ["n3"],
        "n5": ["n1", "n4"],
        "n6": ["n2", "n5"],
        "n7": ["n6"],
    }
    assert checks.reachable([path.end], deps) == set(deps)
    assert [n.claim for n in path.nodes[:3]] == [
        f.text for f in trial.material("W4").facts[:3]
    ]
    copy = original.model_copy(deep=True)
    example = copy.issues[0].example
    example.facts = example.facts.replace(
        "此时 q=2 是素数且 q∣4", "此时 q=2 是素数，且 2∣4"
    )
    nodes = {n.id: n for n in copy.paths[0].nodes}
    nodes["n4"].claim = "q 是素数。"
    nodes["n7"].claim = "q∣P。"
    result = checks.inspect(copy, trial.material("W4"), True)
    assert result.summary.graph == "consistent" and result.summary.math == "review"
    assert result.graphs[0]["predecessors"] == deps
    assert record.read_bytes() == source


def test_second_round_provenance_and_totals():
    from evaluation.proof_retest_report import results, summary

    pairs = results()
    baseline, updated = (summary(batch) for batch in zip(*pairs.values(), strict=True))
    assert (baseline["complete"], baseline["strict"], baseline["total"]) == (
        3,
        0,
        31045,
    )
    assert (updated["complete"], updated["strict"], updated["total"]) == (4, 4, 30459)
    assert (updated["review"], updated["duration_ms"]) == (3, 154611)
    for old, new in pairs.values():
        assert old["options"] == new["options"] and new["provider"] == PRIMARY
        assert new["prompt_version"] == "proof-prompt/2" and not new["edits"]
        assert new["tokens"] == new["metrics"]["input"] + new["metrics"]["output"]


@pytest.mark.parametrize("case", ["W1", "W2", "W3", "W4"])
def test_second_round_semantics(case):
    row = json.loads(
        (trial.RETEST_RESULTS / f"{case}-{PRIMARY}.json").read_text("utf8")
    )
    packet = trial.material(case)
    draft = Draft.model_validate(decode(row["answer"]))
    inspection = checks.inspect(draft, packet, case != "W3")
    nodes = {n.id: n for n in draft.paths[0].nodes}
    quoted = {n.refs[0]: n.claim for n in nodes.values() if n.origin == "教师原始内容"}
    assert all(quoted.get(f.ref, f.text) == f.text for f in packet.facts)
    if case == "W4":
        assert row["outcome"] == "partial" and not row["accepted"]
        assert draft.case == "error" and draft.issues[0].at == "L4"
        assert draft.issues[0].kind == "false" and draft.paths
        assert inspection.failure.step == "T6" and not inspection.summary
        assert 15 == 14 + 1 and 15 % 3 == 0 and 14 % 3 != 0
        return
    assert row["outcome"] == "review" and inspection.summary.graph == "consistent"
    if case == "W1":
        assert draft.case == "existing" and len(quoted) == 5 and not draft.issues
        assert set(nodes["g4"].deps) == {"g1", "g3"}
    elif case == "W2":
        assert draft.case == "gap" and len(quoted) == 4
        assert [(i.kind, i.at) for i in draft.issues] == [("omission", "L4")]
        assert set(nodes["n5"].deps) == {"n1", "n4"}
        assert set(nodes["n6"].deps) == {"n2", "n5"}
    else:
        assert draft.case == "statement" and all(not n.refs for n in nodes.values())
        assert nodes["dis1"].closes == ["a1"] and not nodes[draft.paths[0].end].scope
        for k in range(-60, 61):
            assert (6 * k) ** 2 == 3 * (12 * k**2)
