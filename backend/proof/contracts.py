"""Typed boundaries for docs/math-proof/proof.schema.json. Never coerce model output."""

import json
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    model_validator,
)

AGENT = "Math_Proof_Agent"
PRIMARY = "deepseek-official"
BACKUP = "qwen-official"
Provider = Literal["deepseek-official", "qwen-official"]
Teacher = Literal["教师原始内容", "知识库检索内容"]
Origin = Literal[
    "教师原始内容", "知识库检索内容", "大模型补全内容", "大模型自主生成内容"
]
ID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Text = Annotated[str, Field(pattern=r"\S", max_length=4000)]
Short = Annotated[str, Field(pattern=r"\S", max_length=240)]


def unique(items):
    if len(set(items)) != len(items):
        raise ValueError("重复标识")
    return items


IDs = Annotated[list[ID], AfterValidator(unique)]


def decode(value):
    def pairs(items):
        obj = dict(items)
        if len(items) != len(obj):
            raise ValueError("重复字段")
        return obj

    if len(value) > 128_000:
        raise ValueError("消息过大")
    data = json.loads(value, object_pairs_hook=pairs)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
    raw.encode("utf-8")
    if r"\u0000" in raw:
        raise ValueError("不支持空字符")
    return data


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Request(Wire):
    v: Literal["proof/1"]
    request_id: ID


class Binding(Request):
    """Constructed by trusted server code only, never parsed from a user task."""

    kind: Literal["binding"]
    task_id: ID
    matter_id: ID
    course: ID
    material: ID
    version: PositiveInt
    revision: PositiveInt
    topic: Annotated[str, Field(pattern=r"\S", max_length=200)]
    purpose: Literal["analyze", "original", "supplement", "hint"]
    audience: Literal["review", "proof", "guide"]
    stage: Literal["review", "prepare", "guided"]
    node: ID | None
    level: PositiveInt | None
    providers: Annotated[list[Provider], AfterValidator(unique)]

    @model_validator(mode="after")
    def matrix(self):
        if self.audience == "guide":
            ok = (
                self.stage == "guided"
                and self.purpose == "hint"
                and self.node
                and self.level
                and not self.providers
            )
        else:
            ok = (
                self.level is None
                and (
                    (self.audience == "review" and self.stage == "review")
                    or (self.audience == "proof" and self.stage == "prepare")
                )
                and (
                    (self.purpose == "original" and not self.providers)
                    or self.purpose == "analyze"
                    or (
                        self.purpose == "supplement"
                        and self.audience == "review"
                        and self.providers == [BACKUP]
                    )
                )
            )
        if not ok:
            raise ValueError("用途、阶段、接收方或提供方不匹配")
        return self


class Fact(Wire):
    ref: ID
    role: Literal["given", "line", "goal", "reference"]
    text: Text


class Packet(Wire):
    objective: Text
    focus: Text
    allowed_rules: Annotated[list[Short], AfterValidator(unique)]
    facts: list[Fact] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def refs(self):
        unique([f.ref for f in self.facts])
        return self


class Work(Wire):
    """Private task material. Only teacher-supplied lines may be supplied here."""

    packet: Packet | None = None
    exercise: ID | None = None
    exercise_revision: PositiveInt = 1
    query: str = Field(default="", max_length=500)
    # A local goal may retain explicitly given assumptions at its endpoint.
    local_goal: bool = False
    # Only these source nodes may be sent as raw references to an authorized model.
    export_codes: IDs = Field(default_factory=list)
    teacher_supplement: bool = False

    @model_validator(mode="after")
    def teacher_input(self):
        if bool(self.packet) != bool(self.exercise):
            raise ValueError("教师文本需要独立的材料编号")
        if self.packet:
            for i, fact in enumerate(self.packet.facts, 1):
                if fact.role == "reference" or fact.ref != f"L{i}":
                    raise ValueError("教师材料须按行编号，课程依据由平台生成")
        return self


class Node(Wire):
    id: ID
    kind: Literal[
        "given",
        "assume",
        "define",
        "derive",
        "split",
        "case",
        "join",
        "discharge",
        "conclude",
    ]
    claim: Text
    why: Text
    deps: IDs
    refs: IDs
    origin: Origin
    scope: IDs
    closes: IDs


class Path(Wire):
    id: ID
    method: Short
    nodes: list[Node] = Field(min_length=1, max_length=256)
    end: ID | None


class Example(Wire):
    facts: Text
    refutes: Text
    limits: Text


class Issue(Wire):
    kind: Literal[
        "omission", "missing", "invalid", "false", "ambiguous", "conflict", "unresolved"
    ]
    at: ID | None
    detail: Text
    affected: IDs
    repair: Text
    example: Example | None


class Teaching(Wire):
    node: ID
    difficulty: Text
    check: Text
    back: IDs


class Draft(Wire):
    case: Literal["existing", "gap", "statement", "error"]
    paths: list[Path] = Field(max_length=16)
    issues: list[Issue]
    teaching: list[Teaching]

    @model_validator(mode="after")
    def meaningful(self):
        if not self.issues and (not self.paths or self.case in {"gap", "error"}):
            raise ValueError("缺失路径或问题说明")
        return self


class Evidence(Fact):
    material: ID
    revision: PositiveInt
    page: PositiveInt | None
    locator: Annotated[str, Field(pattern=r"\S", max_length=300)]
    via: Teacher
    origin: Origin

    def fact(self):
        return Fact(ref=self.ref, role=self.role, text=self.text)


class Checks(Wire):
    evidence: Literal["matched", "review"]
    math: Literal["review", "counterexample", "incomplete"]
    graph: Literal["consistent", "partial", "none"]


class Analysis(Wire):
    provider: Provider
    trigger: Literal["primary", "temporary_failure", "teacher_request"]
    prompt: Literal[
        "proof-prompt/1", "proof-prompt/2", "proof-prompt/3", "proof-prompt/4"
    ]
    draft: Draft
    checks: Checks

    @model_validator(mode="after")
    def model_trigger(self):
        if (self.provider == PRIMARY) != (self.trigger == "primary"):
            raise ValueError("提供方与触发原因不符")
        return self


class Resume(Wire):
    step: Literal["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9"]
    at: ID | None
    reason: Text


class Report(Request):
    kind: Literal["report"] = "report"
    artifact_id: ID
    verification: Literal["待核验"] = "待核验"
    evidence: list[Evidence]
    analyses: list[Analysis] = Field(max_length=2)
    notes: list[Text]
    resume: Resume | None

    @model_validator(mode="after")
    def meaningful(self):
        if not (self.evidence or self.analyses or self.notes or self.resume):
            raise ValueError("审阅件为空")
        return self


class Receipt(Request):
    kind: Literal["receipt"] = "receipt"
    outcome: Literal["ready", "review", "partial", "clarify", "missing", "closed"]
    artifact_id: ID | None

    @model_validator(mode="after")
    def reference(self):
        if (self.artifact_id is None) != (self.outcome in {"missing", "closed"}):
            raise ValueError("审阅件引用与结果不符")
        return self


class Source(Wire):
    revision: PositiveInt
    page: PositiveInt


class Hint(Wire):
    status: Literal["hint"] = "hint"
    hint: Annotated[str, Field(pattern=r"\S", max_length=500)]
    source: Source


class Closed(Wire):
    status: Literal["closed"] = "closed"
