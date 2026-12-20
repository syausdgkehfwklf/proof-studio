"""Trusted service inputs and untrusted pretest-draft/1 model replies."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Key = Annotated[str, Field(pattern=r"^i[1-9][0-9]?$")]
Short = Annotated[str, Field(pattern=r"\S", max_length=180)]
Note = Annotated[str, Field(pattern=r"\S", max_length=64)]
Quote = Annotated[str, Field(pattern=r"\S", max_length=12)]
Condition = Literal["independent", "helped", "unknown"]
Conclusion = Literal["correct", "partial", "incorrect", "unstated"]
Reason = Literal["sufficient", "partial", "invalid", "missing", "conflict"]
Issue = Literal["concept", "calculation", "gap", "example", "missing", "conflict"]
VERSION = "pretest/1"
DRAFT = "pretest-draft/1"


class Rejected(ValueError):
    """A service precondition failed. The message contains no reply or private record."""


def require(condition, message):
    if not condition:
        raise Rejected(message)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class Scope(Strict):
    v: Literal["pretest/1"] = VERSION
    kind: Literal["scope"] = "scope"
    scope_id: ID
    mode: Literal["simulation"]
    course_id: ID
    course_revision: ID
    lesson_id: ID
    learner_ref: ID
    topic_id: ID
    objective_id: ID
    attempt_id: ID
    form_revision: ID
    rubric_revision: ID


class Access(Strict):
    """Resolved by the trusted host from its authenticated session, never from a payload."""
    scope: Scope
    role: Literal["teacher", "student", "guide"]
    actor: ID


class Reference(Strict):
    v: Literal["pretest/1"]
    kind: Literal["ref"]
    message_id: ID


class Receipt(Strict):
    v: Literal["pretest/1"]
    kind: Literal["receipt"]
    message_id: ID
    status: Literal["waiting", "review", "applied", "closed"]


class Question(Strict):
    item_id: ID
    skill: ID
    shape: Literal["single", "multi", "argument"]
    question: Annotated[str, Field(pattern=r"\S", max_length=1800)]
    criteria: Annotated[str, Field(pattern=r"\S", max_length=500)]
    options: list[Annotated[str, Field(pattern=r"\S", max_length=100)]] = Field(
        default_factory=list, max_length=64
    )
    selected: bool = True
    required: bool = True
    priority: int = Field(default=10, ge=0, le=999)
    related: list[ID] = Field(default_factory=list, max_length=63)

    @model_validator(mode="after")
    def bounds(self):
        if len(set(self.options)) != len(self.options) or any(
            x not in self.question for x in self.options
        ):
            raise ValueError("选项与题面不符")
        if not self.selected and self.required:
            raise ValueError("未选题不可列为必答项")
        return self


class Activity(Strict):
    activity_id: ID
    question_ref: ID
    text: Short
    recheck: Short


class Probe(Strict):
    pool: ID
    node_id: ID
    item: Question
    question: Annotated[str, Field(pattern=r"\S", max_length=140)]
    resume: Activity
    support: Activity
    uncertain: Activity
    resume_if: Annotated[str, Field(pattern=r"\S", max_length=120)]
    support_if: Annotated[str, Field(pattern=r"\S", max_length=120)]

    @model_validator(mode="after")
    def distinct(self):
        if self.resume.activity_id == self.support.activity_id or self.resume_if == self.support_if:
            raise ValueError("两种解释指向同一活动，无须补测")
        if not self.item.selected or self.item.required or len(self.item.question) > 180:
            raise ValueError("短题应允许结束且不强求猜答")
        return self


class Plan(Strict):
    """A reviewed, versioned snapshot. It is set by the host, not a model or student."""
    full_coverage: bool = False
    questions: list[Question] = Field(min_length=1, max_length=64)
    activities: dict[ID, Activity]
    probes: list[Probe] = Field(default_factory=list)

    @model_validator(mode="after")
    def links(self):
        ids = {q.item_id for q in self.questions}
        if len(ids) != len(self.questions) or not any(q.selected for q in self.questions):
            raise ValueError("题目重复或整卷未选")
        if ids & {"hold", "challenge"}:
            raise ValueError("题号不能与起点指令同名")
        if self.full_coverage and len(self.questions) < 2:
            raise ValueError("单题材料不能代表整卷")
        for q in self.questions:
            if len(set(q.related)) != len(q.related) or not set(q.related).issubset(ids - {q.item_id}):
                raise ValueError("关联题目不存在")
        refs = list(self.activities.values())
        pools = set()
        prompts = {q.question.strip() for q in self.questions}
        for p in self.probes:
            if p.pool in pools or p.item.item_id in ids or p.item.question.strip() in prompts:
                raise ValueError("短题与原卷或范围重复")
            prompts.add(p.item.question.strip())
            ids.add(p.item.item_id)
            pools.add(p.pool)
            refs.extend([p.resume, p.support, p.uncertain])
        if len({r.question_ref for r in refs}) != len(refs):
            raise ValueError("已审问题编号重复")
        return self


class Answer(Strict):
    # No student-supplied question, grade, help state, or external file reference.
    item_id: ID
    text: Annotated[str, Field(max_length=2400)] = ""
    drawing: Annotated[str, Field(pattern=r"\S", max_length=4096)] | None = None


class Submission(Strict):
    task_id: ID
    answers: list[Answer] = Field(min_length=1, max_length=64)


class Help(Strict):
    task_id: ID
    before: Answer
    condition: Literal["helped", "unknown"]
    note: Short


class Verdict(Strict):
    conclusion: Conclusion
    reason: Reason
    issues: list[Issue] = Field(max_length=4)
    basis: Note

    @model_validator(mode="after")
    def compatible(self):
        types = set(self.issues)
        valid = {
            "sufficient": not types and self.conclusion == "correct",
            "missing": types == {"missing"},
            "conflict": types == {"conflict"},
            "partial": bool(types) and types <= {"gap", "example"},
            "invalid": bool(types & {"calculation", "concept"})
            and not types & {"missing", "conflict"},
        }
        if len(types) != len(self.issues) or not valid[self.reason]:
            raise ValueError("理由与问题类型矛盾")
        return self


class Assessed(Verdict):
    key: Key
    quote: Quote


class Held(Strict):
    key: Key
    quote: Quote
    review: Note


class Draft(Strict):
    v: Literal["pretest-draft/1"]
    items: list[Assessed | Held] = Field(min_length=1, max_length=64)


class Formal(Draft):
    kind: Literal["formal_draft"]
    focus: Key | Literal["challenge", "hold"]

    @model_validator(mode="after")
    def starting_point(self):
        for item in self.items:
            if isinstance(item, Held) and self.focus != "hold":
                raise ValueError("存疑时须暂缓")
            if self.focus == "challenge" and item.reason != "sufficient":
                raise ValueError("挑战前须有全部依据")
        return self


class Single(Draft):
    kind: Literal["probe_draft"]
    items: list[Assessed | Held] = Field(min_length=1, max_length=1)


def decode(reply: str, probe: bool) -> Draft:
    def unique(fields):
        result = dict(fields)
        require(len(fields) == len(result), "草稿重复字段")
        return result

    require(isinstance(reply, str) and 0 < len(reply) <= 64000, "草稿缺失或超长")
    obj = json.loads(reply, object_pairs_hook=unique)
    safe = json.dumps(obj, ensure_ascii=False, allow_nan=False)
    safe.encode("utf8")
    require(r"\u0000" not in safe, "空字符")
    return (Single if probe else Formal).model_validate(obj)


class Review(Strict):
    source_ref: ID
    prior_review_id: ID | None = None
    action: Literal["accept", "correct", "hold", "clarify"]
    basis: Annotated[str, Field(pattern=r"\S", max_length=240)]
    revision_note: Annotated[str, Field(max_length=200)] = ""
    changes: dict[ID, Verdict] = Field(default_factory=dict)
    focus_item: ID | None = None
    score: int | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def intention(self):
        if self.action == "correct":
            if not self.revision_note.strip() or not (self.changes or self.focus_item):
                raise ValueError("改判需要明确改动和依据")
        elif self.changes or self.revision_note or self.focus_item:
            raise ValueError("请使用改判操作")
        if self.action in ("hold", "clarify") and self.score is not None:
            raise ValueError("暂缓或澄清期间不能评分")
        return self


class Snapshot(Strict):
    node_id: ID
    activity_id: ID
    scene: Annotated[str, Field(pattern=r"\S", max_length=16000)]
    draft: str = Field(max_length=4096)
    hints: list[Short] = Field(max_length=64)
    pending: Annotated[str, Field(pattern=r"\S", max_length=140)]


class ProbeStart(Strict):
    handoff_id: ID
    prior_revision: int = Field(ge=0)
    pool: ID
    issue_id: ID
    observation: Short
    clarification: Short
    snapshot: Snapshot

    @model_validator(mode="after")
    def new_turn(self):
        if self.observation.strip() == self.clarification.strip():
            raise ValueError("澄清不能重复引用原话")
        return self
