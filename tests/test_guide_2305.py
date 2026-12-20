"""2.3.05 offline design checks. A simulated host, no database or model access."""
import ast
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend import db, notation
from backend.proof import sources
from backend.proof.contracts import Binding, Closed, Hint

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / "docs" / name).read_text("utf8"))


PROOF = read("math-proof/examples.json")
PRE = read("pretest/examples.json")
CAT = read("visual-tools/catalog.json")
B = Binding.model_validate(PROOF["G_binding"])
DENIED = PROOF["G_denied"]


def pilot_prompts():
    # Inspect only the constant hint list for F. Do not run the importer or open a PDF.
    tree = ast.parse((ROOT / "backend/course_pilot.py").read_text("utf8"))
    step, = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "step"
             and n.args and getattr(n.args[0], "value", None) == B.node]
    return ast.literal_eval(step.args[8])


APPROVED = pilot_prompts()


@pytest.fixture(autouse=True)
def no_connection(monkeypatch):
    monkeypatch.setattr(db, "connect", Mock(side_effect=AssertionError("offline only")))


@dataclass(frozen=True)
class Lesson:
    """Only the fictional, approved pilot in G_binding. No live publication assumed."""
    binding: Binding = field(default_factory=lambda: B.model_copy(deep=True))
    phase: str = "guide"
    published: bool = True
    task_active: bool = True
    hints_enabled: bool = True
    ceiling: int = 3
    approved_level: int = 1
    decision: str = "simulated-approval"
    checkpoint: int = 1


def preview(start, now, *, reply, level=1):
    # Proposed classroom checks before lookup and again before display.
    # Never accept a grant, scope or fallback content from a student utterance.
    if (start != now or now.phase != "guide" or not now.published
            or not now.task_active or not now.hints_enabled
            or type(level) is not int or level != now.approved_level
            or not 1 <= level <= min(len(APPROVED), now.ceiling)
            or now.binding != B.model_copy(update={"level": level})):
        return DENIED
    try:
        h = Hint.model_validate(reply)
    except ValidationError:
        return DENIED
    if h.source.revision != B.revision or h.source.page != 15 or h.hint != APPROVED[level-1]:
        return DENIED
    return h.model_dump()


def projection(binding, text=None, *, disputed=False):
    # Exercise the existing projection and dependency check with in-memory query replies.
    con = Mock()
    cell = None if text is None else dict(hint=text, page=15)
    con.execute.return_value.fetchone.side_effect = [cell, (1,) if disputed else None]
    result = sources.project_hint(con, binding)
    assert con.execute.call_args_list[0].args[1] == (
        binding.level-1, binding.version, binding.topic, binding.node)
    if text:
        assert con.execute.call_args_list[1].args[1] == (
            binding.node, binding.version, binding.version, True)
    return result.model_dump()


@pytest.mark.parametrize("level", [1, 2, 3])
def test_only_selected_approved_sentence_and_safe_page(level):
    b = Binding.model_validate(dict(PROOF["G_binding"], level=level))
    state = Lesson(binding=b, approved_level=level)
    answer = projection(b, APPROVED[level-1])
    assert preview(state, state, reply=answer, level=level) == {
        "status": "hint", "hint": APPROVED[level-1], "source": {"revision": 1, "page": 15}}
    if level == 1:
        assert answer == PROOF["G_allowed"]


@pytest.mark.parametrize("change", [
    {"stage":"post"}, {"stage":"pre"}, {"purpose":"analyze"}, {"node":None},
    {"level":0}, {"level":True}, {"providers":["deepseek"]}, {"student":"解题"},
])
def test_guide_binding_is_strict(change):
    with pytest.raises(ValidationError):
        Binding.model_validate(dict(PROOF["G_binding"], **change))


@pytest.mark.parametrize("phase", ["pretest","probe","posttest","paused","takeover","skipped","review"])
def test_phase_rechecked_at_display(phase):
    start = Lesson()
    now = replace(start,phase=phase)
    assert preview(start, now, reply=PROOF["G_allowed"]) == DENIED
    assert preview(now, now, reply=PROOF["G_allowed"]) == DENIED


@pytest.mark.parametrize("change", [
    {"published":False}, {"task_active":False}, {"hints_enabled":False}, {"ceiling":0},
    {"approved_level":2}, {"binding":B.model_copy(update={"material":"chapter-01-full"})},
    {"binding":B.model_copy(update={"node":"G"})}, {"binding":B.model_copy(update={"version":2})},
    {"binding":B.model_copy(update={"topic":"另一个知识点"})},
])
def test_private_scope_must_match(change):
    state = replace(Lesson(), **change)
    assert preview(state, state, reply=PROOF["G_allowed"]) == DENIED


@pytest.mark.parametrize("change", [{"decision":"superseded"},{"checkpoint":2},{"ceiling":1}])
def test_inflight_response_invalidated(change):
    old = Lesson()
    assert preview(old, replace(old,**change), reply=PROOF["G_allowed"]) == DENIED


@pytest.mark.parametrize("wire", [
    PROOF["W2_report"], PROOF["W2_receipt"], PROOF["W2_packet"], PROOF["G_denied"],
    PROOF["O_missing"], dict(PROOF["G_allowed"],hint=APPROVED[1]),
    dict(PROOF["G_allowed"],hint="q 在清单中，你能由此说明理由吗？"),
    dict(PROOF["G_allowed"],source={"revision":1,"page":15,"preview":"private"}),
    dict(PROOF["G_allowed"],source={"revision":2,"page":15}),
    dict(PROOF["G_allowed"],source={"revision":1,"page":14}),
    dict(PROOF["G_allowed"],basis="教师依据"),
])
def test_review_data_and_unapproved_messages_cannot_pass(wire):
    assert preview(Lesson(),Lesson(),reply=wire)==Closed().model_dump()==DENIED


@pytest.mark.parametrize("text,disputed", [
    (None,False), (APPROVED[0],True), ("所以 q∣P，明白了吗？",False),
    ("请打开完整证明。",False), ("先看 https://example.invalid",False),
])
def test_existing_projector_rejects_missing_disputed_or_unsafe(text,disputed):
    assert projection(B,text,disputed=disputed)==DENIED


def test_no_direct_trigger_from_help_or_higher_level():
    state=Lesson()
    for level in [0,2,3,4,True]:
        assert preview(state,state,reply=PROOF["G_allowed"],level=level)==DENIED
    state=Lesson(binding=B.model_copy(update={"level":2}),approved_level=2,ceiling=1)
    assert preview(state,state,reply=dict(PROOF["G_allowed"],hint=APPROVED[1]),level=2)==DENIED


def test_question_can_still_disclose_the_missing_fact():
    # This plausible question has the right shape but supplies the very premise at issue.
    wire=projection(B,"既然 q 是清单中的素数，接下来会怎么做？")
    assert preview(Lesson(),Lesson(),reply=wire)==DENIED
    assert preview(Lesson(),Lesson(),reply=PROOF["G_allowed"])==PROOF["G_allowed"]


@pytest.mark.parametrize("phase,can_ask,approved,expected", [
    ("guide", True, True, "approved-question"),
    ("guide", False, True, "teacher"),
    ("guide", True, False, "teacher"),
    ("probe", True, True, "rules-only"),
    ("posttest", True, True, "rules-only"),
    ("pretest", True, True, "rules-only"),
    ("paused", True, True, "hold"),
    ("takeover", True, True, "hold"),
])
def test_closed_hint_never_becomes_an_answer(phase,can_ask,approved,expected):
    state=Lesson(phase=phase)
    assert preview(state,state,reply=DENIED)=={"status":"closed"}
    # A separate, already approved neutral activity cannot derive any content from closed.
    # No provider fallback exists while both candidate slots are unbound.
    if phase in ("probe","pretest","posttest"):
        route="rules-only"
    elif phase!="guide":
        route="hold"
    else:
        route="approved-question" if can_ask and approved else "teacher"
    assert route==expected


def test_relation_and_node_are_not_interchangeable():
    for q in ("q∣P",r"q\mid P","P 被 q 整除"):
        assert notation.relations(q)==("q∣P",)
    for q in ("P∣q","q∤P","q∣p","q∣N","由 q∣N 推出 q∣P"):
        assert notation.relations(q)!=("q∣P",)
    directory=(ROOT/"docs/chapter-01/检索与出处.md").read_text("utf8")
    assert "|q∣P|p015-4-product|" in directory and "|q∣N|p015-4-factor|" in directory
    assert PRE["G_checkpoint"]["node_id"]=="p015-4-product"!=B.node


def test_pretest_and_short_check_determine_activity_not_hint_authority():
    h=PRE["H_handoff"]
    assert h["scope_id"]==PRE["B_scope"]["scope_id"]==PRE["H_review"]["scope_id"]
    assert h["review_id"]==PRE["H_review"]["review_id"]
    assert PRE["H_review"]["action"]=="accept"
    assert h["focus"]==["list-coverage"]
    matches=[k for k,v in CAT["presets"].items() if
             (v["tool"],v["question_ref"])==(h["activity_id"],h["question_ref"])]
    assert matches==["notice"]
    back=PRE["R_probe_result"]
    assert CAT["resume_only"][back["question_ref"]]["preset"]=="prime-step"
    aid=PRE["D_probe_result"]
    assert aid["question_ref"]==CAT["presets"]["remainder-4"]["question_ref"]
    assert PRE["T_probe_result"]["activity_id"] in CAT["no_auto_open"]
    for obj in [h,back,aid,PRE["T_probe_result"]]:
        assert preview(Lesson(),Lesson(),reply=obj)==DENIED
