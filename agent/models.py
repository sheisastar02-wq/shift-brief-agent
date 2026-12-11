"""데이터 모델 — 이벤트, 프로필, 판단 결과, trace 레코드.

trace 스키마는 설계서(design-A.md §6)의 한 줄 = 한 판단 형식을 그대로 따릅니다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Decision = Literal["today", "this_week", "info", "silence"]
GateName = Literal["change", "silence", "relevance", "classify", "approval", "run"]


# --------------------------------------------------------------------------- 입력
class DocRef(BaseModel):
    doc_id: str
    revision: int | None = None


class Event(BaseModel):
    """입력 이벤트. 원문 전문은 담지 않고 '무엇이 바뀌었는지'만 가리킨다.

    원문은 반드시 읽기 도구로 다시 읽게 만들어, '원문은 데이터(지시 아님)' 원칙과
    '카드에 넣기 전 원본 재확인' 관문을 코드로 강제합니다.
    """

    event_id: str
    received_at: datetime
    source: str
    kind: Literal["notice", "handover", "shift", "weather", "delivery"]
    ref: DocRef
    related: list[str] = Field(default_factory=list)
    hint: str = ""


# --------------------------------------------------------------------------- 프로필
class UserProfile(BaseModel):
    name: str
    role: str
    store_id: str
    store_name: str
    day_status: str = "근무"
    categories: list[str] = Field(default_factory=list)


class BriefingStyle(BaseModel):
    max_items: int = 3
    detail: Literal["간결", "상세"] = "간결"
    include_quotes: bool = False


class Preferences(BaseModel):
    briefing_style: BriefingStyle = Field(default_factory=BriefingStyle)
    notify_before_minutes: int = 60
    do_not_interrupt_day_status: list[str] = Field(default_factory=lambda: ["휴무", "연차"])
    external_actions: str = "초안까지만 작성하고 게시는 승인 후"


class History(BaseModel):
    last_briefing_at: datetime | None = None
    alerted_ids: list[str] = Field(default_factory=list)
    resolved_ids: list[str] = Field(default_factory=list)
    seen_revisions: dict[str, int] = Field(default_factory=dict)


class Profile(BaseModel):
    version: str
    user: UserProfile
    goals: list[str] = Field(default_factory=list)
    preferences: Preferences = Field(default_factory=Preferences)
    history: History = Field(default_factory=History)


# --------------------------------------------------------------------------- 관문 1·2
class GateOutcome(BaseModel):
    """변화 감지·침묵 관문의 결과. passed=False 이면 그 사유가 trace 에 남습니다."""

    gate: GateName
    passed: bool
    decided: Literal["continue", "silence", "error"]
    reason: str
    evidence: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)


class Candidate(BaseModel):
    """관문 1·2를 통과해 LLM 판단으로 넘어가는 후보."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    event: Event
    doc: dict[str, Any]
    doc_id: str
    doc_type: str
    title: str
    hours_left: float | None = None
    urgency: int = 0
    category_match: bool = False
    new_item_ids: list[str] = Field(default_factory=list)
    shift_change: dict[str, Any] | None = None
    signals: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- 관문 3·4
class EvidenceRef(BaseModel):
    doc_id: str
    lines: str | None = None  # "3-5" 처럼 1부터 세는 줄 범위


class TriageOutput(BaseModel):
    """LLM(Deep Agents)이 돌려주는 판단. 서버에서 다시 검증한 뒤 카드에 씁니다."""

    model_config = ConfigDict(extra="ignore")

    decision: Decision
    priority: int = Field(default=3, ge=1, le=5, description="1이 가장 급함")
    reason: str = Field(description="한국어 한 문장 근거")
    evidence: list[EvidenceRef] = Field(default_factory=list)
    needs_external_action: bool = False
    external_kind: Literal["notice_post", "reply", "none"] = "none"
    external_target: str | None = None
    action_steps: list[str] = Field(default_factory=list)


class TriageBatchItem(TriageOutput):
    """한 번의 판단 호출로 여러 후보를 처리할 때, 각 항목에 원문 id 를 붙입니다."""

    doc_id: str


class TriageBatch(BaseModel):
    """Deep Agents 가 한 번에 돌려주는 판단 묶음(호출 수·지연을 줄입니다)."""

    model_config = ConfigDict(extra="ignore")

    items: list[TriageBatchItem] = Field(default_factory=list)


class ItemDecision(BaseModel):
    """관문 3·4를 거친 항목 하나의 최종 판단(카드/보류/침묵)."""

    event_id: str
    doc_id: str
    doc_type: str
    title: str
    decision: Decision
    priority: int
    reason: str
    evidence: list[EvidenceRef] = Field(default_factory=list)
    evidence_verified: bool = False
    evidence_origin: Literal["llm", "server", "rule"] = "llm"
    quotes: list[str] = Field(default_factory=list)
    needs_external_action: bool = False
    external_kind: str = "none"
    external_target: str | None = None
    action_steps: list[str] = Field(default_factory=list)
    judged_by: Literal["llm", "rule"] = "rule"
    urgency: int = 0
    status: Literal["selected", "deferred", "silenced"] = "selected"
    selection_note: str = ""


# --------------------------------------------------------------------------- trace
class TraceRecord(BaseModel):
    """traces/<run_id>.jsonl 한 줄. 키·비밀값은 절대 들어가지 않습니다."""

    ts: datetime
    run_id: str
    profile: str
    event_id: str
    gate: GateName
    decided: str
    reason: str
    evidence: list[str] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
    external_action: dict[str, Any] | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
