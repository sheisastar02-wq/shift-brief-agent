"""관문 3 — 관련성·우선순위 판단.

두 가지 구현이 같은 인터페이스를 따릅니다.
- `LLMJudge`: Deep Agents(`create_deep_agent`)가 읽기 도구로 원문을 확인하고 판단합니다.
- `RuleJudge`: 키가 없거나 테스트할 때 쓰는 결정적 대체 판단. 규칙은 LLM 프롬프트와 동일합니다.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any

from .models import Candidate, EvidenceRef, Profile, TriageBatch, TriageOutput
from .store import Store
from .tools import ToolLedger, triage_batch_prompt, triage_prompt


# --------------------------------------------------------------------------- 공통
def _pick_lines(doc: dict[str, Any], keywords: list[str]) -> str | None:
    lines = doc.get("lines") or []
    hits = [i + 1 for i, text in enumerate(lines) if any(k in str(text) for k in keywords)]
    if not hits:
        return None
    lo, hi = hits[0], hits[-1]
    return f"{lo}-{hi}" if hi > lo else str(lo)


def _handover_lines(doc: dict[str, Any], item_ids: list[str]) -> str | None:
    items = doc.get("items") or []
    idx = [i + 1 for i, item in enumerate(items) if str(item.get("item_id")) in item_ids]
    if not idx:
        return None
    lo, hi = min(idx), max(idx)
    return f"{lo}-{hi}" if hi > lo else str(lo)


def fmt_duration(hours: float | None) -> str:
    """남은 시간을 사람이 읽는 말로. 72시간을 넘으면 일 단위로 씁니다."""
    if hours is None:
        return "마감 없음"
    if hours < 0:
        return "마감 지남"
    if hours <= 72:
        return f"약 {hours:.0f}시간"
    return f"약 {hours / 24:.0f}일"


def evidence_label(doc_id: str, lines: str | None) -> str:
    """'notice-1302', '3-5' → 'notice-1302#L3-L5'"""
    spec = normalize_line_spec(lines)
    if not spec:
        return doc_id
    if "-" in spec:
        lo, hi = spec.split("-")
        return f"{doc_id}#L{lo}-L{hi}"
    return f"{doc_id}#L{spec}"


def normalize_line_spec(spec: str | None) -> str | None:
    """LLM이 'L3-L5', '3~5', '3,4,5', '전체' 등으로 써도 '3-5' 로 맞춥니다."""
    if not spec:
        return None
    text = str(spec).strip().replace("~", "-").replace("—", "-").replace("–", "-")
    if text in {"전체", "all", "ALL", "-"}:
        return None
    if "," in text:
        nums = [int(x) for x in re.findall(r"\d+", text)]
        if not nums:
            return None
        return f"{min(nums)}-{max(nums)}" if max(nums) > min(nums) else str(min(nums))
    m = re.fullmatch(r"\s*L?\s*(\d+)\s*(?:-\s*L?\s*(\d+))?\s*", text)
    if not m:
        return None
    start = int(m.group(1))
    end = int(m.group(2) or start)
    return f"{start}-{end}" if end > start else str(start)


def validate_evidence(
    store: Store, refs: list[EvidenceRef], include_quotes: bool
) -> tuple[list[EvidenceRef], bool, list[str]]:
    """LLM이 인용한 근거를 서버에서 다시 확인합니다(없는 문서·줄 범위는 버림)."""
    valid: list[EvidenceRef] = []
    quotes: list[str] = []
    for ref in refs[:3]:
        doc_id, _, embedded = str(ref.doc_id).partition("#")
        spec_raw = ref.lines or (embedded.lstrip("L") if embedded else None)
        doc = store.doc(doc_id)
        if doc is None:
            continue
        spec = normalize_line_spec(spec_raw)
        if spec_raw and spec is None and not str(spec_raw).strip().isdigit():
            continue
        if spec:
            lines = store.slice_lines(doc_id, spec)
            if not lines:
                continue
            if include_quotes:
                quotes.extend(lines)
        valid.append(EvidenceRef(doc_id=doc_id, lines=spec))
    return valid, bool(valid), quotes


def server_evidence(candidate: Candidate, store: Store) -> list[EvidenceRef]:
    """LLM이 근거를 주지 않았을 때 원문에서 서버가 직접 근거 줄을 보강합니다.

    '근거 없는 카드는 만들지 않는다' 원칙을 지키되, 근거 누락 때문에 카드를 버리지는 않습니다.
    """
    doc = candidate.doc
    if candidate.doc_type == "handover":
        spec = _handover_lines(doc, candidate.new_item_ids)
        if not spec:
            items = [i for i in doc.get("items", []) if not i.get("done")]
            spec = f"1-{len(items)}" if len(items) > 1 else ("1" if items else None)
        return [EvidenceRef(doc_id=candidate.doc_id, lines=spec)] if spec else []
    if candidate.doc_type == "shift":
        return [EvidenceRef(doc_id=candidate.doc_id, lines="1")]
    if candidate.doc_type in ("weather", "delivery"):
        n = len(doc.get("lines") or [])
        spec = f"1-{min(4, n)}" if n > 1 else ("1" if n else None)
        return [EvidenceRef(doc_id=candidate.doc_id, lines=spec)] if spec else []
    spec = _pick_lines(doc, ["까지", "삭제", "회신", "인증샷", "신청", "마감"])
    if not spec:
        n = len(doc.get("lines") or [])
        spec = f"1-{min(3, n)}" if n > 1 else None
    return [EvidenceRef(doc_id=candidate.doc_id, lines=spec)] if spec else []


def format_evidence(store: Store, refs: list[EvidenceRef]) -> list[str]:
    return [evidence_label(ref.doc_id, ref.lines) for ref in refs]


# --------------------------------------------------------------------------- 규칙 판단
class RuleJudge:
    """결정적 판단기. LLM 없이도 관문·침묵·승인 로직을 그대로 검증할 수 있게 합니다."""

    name = "rule"

    def decide(self, candidate: Candidate, store: Store, profile: Profile, now: datetime) -> TriageOutput:
        doc = candidate.doc
        doc_type = candidate.doc_type

        if doc_type in ("weather", "delivery"):
            refs = [EvidenceRef(doc_id=candidate.doc_id, lines=_pick_lines(doc, ["비 또는 눈", "15시"]))]
            for related in candidate.event.related:
                rdoc = store.doc(related) or {}
                refs.append(EvidenceRef(doc_id=related, lines=_pick_lines(rdoc, ["지연"])))
            return TriageOutput(
                decision="info",
                priority=4,
                reason="오후 15시부터 비·눈, 물류 1~2시간 지연 — 오늘 오후 CS 대비용 정보",
                evidence=[r for r in refs if r.lines],
                needs_external_action=False,
                external_kind="none",
                action_steps=["오후 2시 이후 배송 문의에는 '기상 상황에 따른 지연'으로 안내"],
            )

        if doc_type == "shift" and candidate.shift_change:
            entry = candidate.shift_change
            return TriageOutput(
                decision="today",
                priority=1,
                reason=(
                    f"내 시프트가 {entry['changed_from']['start']}→{entry['start']} 로 30분 앞당겨짐"
                    " — 출근·브리핑 시각을 다시 계산"
                ),
                evidence=[EvidenceRef(doc_id=candidate.doc_id, lines="1")],
                needs_external_action=False,
                external_kind="none",
                action_steps=[f"{entry['start']}까지 출근", "오전 재고 실사 동선에 맞춰 오픈 준비 순서 조정"],
            )

        if doc_type == "handover":
            if candidate.category_match:
                items = [i for i in doc.get("items", []) if str(i.get("item_id")) in candidate.new_item_ids]
                steps = [f"{i.get('text')}" for i in items[:2]] or ["인수인계 항목 확인"]
                others = [
                    i for i in doc.get("items", [])
                    if not i.get("done") and str(i.get("item_id")) not in candidate.new_item_ids
                ]
                reason = (
                    f"인수인계에서 내 담당({', '.join(profile.user.categories)}) 항목 "
                    + ", ".join(str(i.get('item_id')) for i in items)
                    + " — 오픈 전 처리 필요"
                )
                if others:
                    reason += f" — 담당 밖 미완료 {len(others)}건은 참고만"
                return TriageOutput(
                    decision="today",
                    priority=2,
                    reason=reason,
                    evidence=[EvidenceRef(doc_id=candidate.doc_id, lines=_handover_lines(doc, candidate.new_item_ids))],
                    needs_external_action=False,
                    external_kind="none",
                    action_steps=steps,
                )
            return TriageOutput(
                decision="info",
                priority=3,
                reason="인수인계 항목이 내 담당 카테고리 밖 — 참고만",
                evidence=[EvidenceRef(doc_id=candidate.doc_id, lines=_handover_lines(doc, candidate.new_item_ids))],
                needs_external_action=False,
                external_kind="none",
                action_steps=[],
            )

        # 공지
        hours = candidate.hours_left
        deadline_note = fmt_duration(hours)
        ev = EvidenceRef(doc_id=candidate.doc_id, lines=_pick_lines(doc, ["까지", "삭제", "회신", "인증샷", "신청"]))
        if hours is not None and hours <= 48 and candidate.signals.get("scope_mine"):
            return TriageOutput(
                decision="today",
                priority=1,
                reason=f"전사 긴급 공지, 마감까지 {deadline_note} — 회신(인증샷)까지 필요해 오늘 처리",
                evidence=[ev],
                needs_external_action=True,
                external_kind="notice_post",
                external_target="매장 단톡방",
                action_steps=["매장 PC에서 대상 프로그램 삭제", "제어판 화면 인증샷 촬영", "공지 댓글로 회신"],
            )
        if hours is not None and hours <= 168:
            return TriageOutput(
                decision="this_week",
                priority=3,
                reason=f"이번 주 안에 처리하면 되는 안내 (마감까지 {deadline_note})",
                evidence=[ev],
            )
        return TriageOutput(
            decision="info",
            priority=4,
            reason=f"마감이 다음 달 이후(마감까지 {deadline_note}) — 지금 행동 불필요, 정보만 보관",
            evidence=[ev],
        )


# --------------------------------------------------------------------------- LLM 판단
class LLMJudge:
    """Deep Agents 판단기. 한 번의 호출로 후보 여러 건을 판단하고, 근거는 서버에서 재검증합니다."""

    name = "llm"

    def __init__(self, agent: Any, store: Store, ledger: ToolLedger, run_id: str = "run") -> None:
        self.agent = agent
        self.store = store
        self.ledger = ledger
        self.run_id = run_id
        self.last_tool_calls: list[str] = []

    # ------------------------------------------------------------------ 단건
    def decide(self, candidate: Candidate, profile: Profile, now: datetime) -> TriageOutput:
        results = self.decide_many([candidate], profile, now)
        out = results.get(candidate.doc_id)
        if out is None:
            raise RuntimeError(f"판단 누락: {candidate.doc_id}")
        return out

    # ------------------------------------------------------------------ 묶음
    def decide_many(self, candidates: list[Candidate], profile: Profile, now: datetime) -> dict[str, TriageOutput]:
        if not candidates:
            return {}
        date = f"{now:%Y-%m-%d}"
        shift = self.store.my_shift(profile, date)
        prompt = triage_batch_prompt(candidates, profile, now, shift)
        config = {"configurable": {"thread_id": f"{self.run_id}-batch-{now:%H%M%S}"}}
        mark = self.ledger.mark()

        result: Any = None
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                result = self.agent.invoke({"messages": [{"role": "user", "content": prompt}]}, config)
                break
            except Exception as exc:  # 레이트리밋·일시 오류는 짧게 쉬고 재시도
                last_error = exc
                time.sleep(5 * (attempt + 1))
        self.last_tool_calls = self.ledger.since(mark)
        if result is None:
            raise RuntimeError(f"LLM 판단 실패: {type(last_error).__name__}") from last_error

        structured = _structured(result)
        batch = _to_batch(structured)
        if batch is None or not batch.items:
            batch = _to_batch(_json_from_text(_last_text(result)))
        if batch is None or not batch.items:
            # 모델이 단일 객체로 답한 경우(후보가 하나일 때)도 살립니다.
            if len(candidates) == 1:
                single = _to_output(structured) or _to_output(_json_from_text(_last_text(result)))
                if single is not None:
                    return {candidates[0].doc_id: single}
            raise ValueError("구조화된 판단을 받지 못했습니다")

        out: dict[str, TriageOutput] = {}
        for item in batch.items:
            data = item.model_dump()
            doc_id = str(data.pop("doc_id", "") or "")
            if not doc_id and len(candidates) == 1:
                doc_id = candidates[0].doc_id
            if not doc_id:
                continue
            out[doc_id] = TriageOutput.model_validate(data)
        return out


def _to_output(obj: Any) -> TriageOutput | None:
    if obj is None:
        return None
    if isinstance(obj, TriageOutput):
        return obj
    if isinstance(obj, dict):
        try:
            return TriageOutput.model_validate(obj)
        except Exception:
            return None
    return None


def _to_batch(obj: Any) -> TriageBatch | None:
    if obj is None:
        return None
    if isinstance(obj, TriageBatch):
        return obj
    if isinstance(obj, TriageOutput):
        return None
    if isinstance(obj, dict):
        if "items" in obj:
            try:
                return TriageBatch.model_validate(obj)
            except Exception:
                return None
        try:
            return TriageBatch(items=[obj])
        except Exception:
            return None
    return None


def _structured(result: Any) -> Any:
    if isinstance(result, dict):
        return result.get("structured_response")
    return getattr(result, "structured_response", None)


def _last_text(result: Any) -> str:
    messages = result.get("messages") if isinstance(result, dict) else getattr(result, "messages", None)
    if not messages:
        return ""
    for msg in reversed(messages):
        content = getattr(msg, "content", None)
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = [p.get("text", "") for p in content if isinstance(p, dict)]
            joined = "\n".join(parts).strip()
            if joined:
                return joined
    return ""


def _json_from_text(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        candidate = text[start : end + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None
