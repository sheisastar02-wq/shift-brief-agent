"""관문 1·2 — 이벤트 변화 감지와 침묵 판정.

여기는 LLM 을 부르지 않습니다. 값싸고 확실한 규칙으로 먼저 걸러, 알릴 이유가 없는
일에는 조용히 있고(비용 0), 남은 후보만 3단계(LLM 판단)로 넘깁니다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .models import Candidate, Event, GateOutcome, ItemDecision, Profile
from .store import Store, doc_deadline_hours


# --------------------------------------------------------------------------- 관문 1
def gate_change(event: Event, store: Store, profile: Profile) -> GateOutcome:
    """이 이벤트가 '사용자가 아직 보지 못한 변화'인지 확인합니다."""
    doc = store.doc(event.ref.doc_id)
    call = f"read_doc_meta({event.ref.doc_id})"
    if doc is None:
        return GateOutcome(
            gate="change",
            passed=False,
            decided="error",
            reason=f"원문 없음 — {event.ref.doc_id}",
            tool_calls=[call],
        )

    seen = int(profile.history.seen_revisions.get(event.ref.doc_id, 0) or 0)
    target_rev = event.ref.revision if event.ref.revision is not None else int(doc.get("revision") or 0)
    oldest = int(doc.get("revision") or 0)

    if target_rev <= seen:
        return GateOutcome(
            gate="change",
            passed=False,
            decided="silence",
            reason=(
                f"변화 없음 — {event.ref.doc_id} rev{target_rev} 는 이미 확인한 리비전"
                f"(rev{seen})이고 원문도 rev{oldest} 그대로"
            ),
            evidence=[f"{event.ref.doc_id}#rev{oldest}"],
            tool_calls=[call],
        )

    before = "처음 확인" if seen == 0 else f"rev{seen}"
    return GateOutcome(
        gate="change",
        passed=True,
        decided="continue",
        reason=(
            f"새 변화 — {event.ref.doc_id} {before} → rev{target_rev}"
            + (f" (원문 rev{oldest})" if oldest and oldest != target_rev else "")
        ),
        evidence=[f"{event.ref.doc_id}#rev{target_rev}"],
        tool_calls=[call],
    )


# --------------------------------------------------------------------------- 관문 2
def gate_silence(event: Event, store: Store, profile: Profile) -> GateOutcome:
    """중복·완료·타 지점·휴무는 '알릴 이유가 없는 일'이므로 침묵합니다."""
    doc = store.doc(event.ref.doc_id)
    call = f"read_doc({event.kind}, {event.ref.doc_id})"
    if doc is None:
        return GateOutcome(
            gate="silence", passed=False, decided="error",
            reason=f"원문 없음 — {event.ref.doc_id}", tool_calls=[call],
        )

    # 1) 휴무·연차 — 무응답 시간대에는 아무것도 만들지 않습니다.
    if profile.user.day_status in profile.preferences.do_not_interrupt_day_status:
        return GateOutcome(
            gate="silence", passed=False, decided="silence",
            reason=f"휴무 — day_status={profile.user.day_status}, 알림 중단",
            evidence=[f"{event.ref.doc_id}"], tool_calls=[call],
        )

    # 2) 타 지점 문서
    if doc.get("scope") == "store" and doc.get("store_id") not in (None, profile.user.store_id):
        return GateOutcome(
            gate="silence", passed=False, decided="silence",
            reason=(
                f"다른 지점 문서 — {doc.get('store_id')} 대상"
                f"(내 지점 {profile.user.store_id})"
            ),
            evidence=[f"{event.ref.doc_id}"], tool_calls=[call],
        )

    # 3) 이미 처리 완료
    if event.ref.doc_id in profile.history.resolved_ids:
        return GateOutcome(
            gate="silence", passed=False, decided="silence",
            reason="이미 처리 완료로 표시된 항목(resolved_ids)",
            evidence=[f"{event.ref.doc_id}"], tool_calls=[call],
        )

    # 4) 종결·완료 상태
    if doc.get("doc_type") == "handover":
        items = doc.get("items") or []
        open_items = [i for i in items if not i.get("done")]
        if items and not open_items:
            return GateOutcome(
                gate="silence", passed=False, decided="silence",
                reason=f"완료 — 인수인계 항목 {len(items)}건이 모두 체크됨",
                evidence=[f"{event.ref.doc_id}#L1-L{len(items)}"], tool_calls=[call],
            )
    if str(doc.get("status")) in {"closed", "done", "acked"}:
        return GateOutcome(
            gate="silence", passed=False, decided="silence",
            reason=f"종결 — 문서 상태 {doc.get('status')}", tool_calls=[call],
        )

    # 5) 재공지(내용 중복)
    dup, other = store.is_duplicate(event.ref.doc_id, profile.history.alerted_ids)
    if dup:
        return GateOutcome(
            gate="silence", passed=False, decided="silence",
            reason=(
                f"중복 — {other} 와 같은 내용의 재공지(앞머리 꼬리표·공백 제외 후 동일)."
                f" 이미 {other} 로 알림"
            ),
            evidence=[f"{event.ref.doc_id}", f"{other}"], tool_calls=[call],
        )

    return GateOutcome(
        gate="silence", passed=True, decided="continue",
        reason="침묵 조건 없음 — 3단계(관련성·우선순위) 판단으로 넘김",
        evidence=[f"{event.ref.doc_id}"], tool_calls=[call],
    )


# --------------------------------------------------------------------------- 후보 구성
def _relevant_handover_items(doc: dict[str, Any], profile: Profile) -> tuple[list[dict], list[dict]]:
    """(내 담당 미완료 항목, 담당 밖 미완료 항목). 담당 여부가 개인화의 기준입니다."""
    items = doc.get("items") or []
    mine: list[dict] = []
    others: list[dict] = []
    for item in items:
        if item.get("done"):
            continue
        if item.get("category") in profile.user.categories:
            mine.append(item)
        else:
            others.append(item)
    return mine, others


def _urgency(hours_left: float | None, *, scope_mine: bool, category_match: bool,
             shift_change: bool, doc_type: str) -> int:
    if hours_left is None:
        base = 25
    elif hours_left <= 24:
        base = 100
    elif hours_left <= 48:
        base = 85
    elif hours_left <= 72:
        base = 70
    elif hours_left <= 168:
        base = 45
    else:
        base = 15
    if scope_mine:
        base += 5
    if category_match:
        base += 10
    if shift_change:
        base += 40
    if doc_type in ("weather", "delivery"):
        base = min(base, 30)
    return base


def build_candidate(event: Event, store: Store, profile: Profile, now: datetime) -> Candidate:
    doc = store.doc(event.ref.doc_id) or {}
    doc_type = str(doc.get("doc_type") or event.kind)
    hours_left = doc_deadline_hours(doc, now)
    scope_mine = doc.get("scope") in ("all-stores", "region", None) or doc.get("store_id") == profile.user.store_id

    new_items: list[dict] = []
    other_items: list[dict] = []
    category_match = False
    if doc_type == "handover":
        mine, other_items = _relevant_handover_items(doc, profile)
        new_items = mine
        category_match = any(i.get("category") in profile.user.categories for i in mine)

    shift_change = None
    if doc_type == "shift":
        entry = store.my_shift(profile, "2026-12-11")
        if entry and entry.get("changed_from"):
            shift_change = entry

    return Candidate(
        event=event,
        doc=doc,
        doc_id=event.ref.doc_id,
        doc_type=doc_type,
        title=str(doc.get("title") or event.ref.doc_id),
        hours_left=hours_left,
        urgency=_urgency(
            hours_left,
            scope_mine=bool(scope_mine),
            category_match=category_match,
            shift_change=shift_change is not None,
            doc_type=doc_type,
        ),
        category_match=category_match,
        new_item_ids=[str(i.get("item_id")) for i in new_items],
        shift_change=shift_change,
        signals={
            "scope_mine": bool(scope_mine),
            "scope": doc.get("scope"),
            "deadline": doc.get("deadline"),
            "other_open_items": [i.get("item_id") for i in other_items],
            "categories": profile.user.categories,
        },
    )


# --------------------------------------------------------------------------- 관문 4(선정)
DECISION_ORDER = {"today": 0, "this_week": 1, "info": 2}


def select_items(items: list[ItemDecision], profile: Profile) -> tuple[list[ItemDecision], list[ItemDecision]]:
    """오늘 처리 → 이번 주 → 정보 순으로 정렬해 max_items 까지만 카드에 싣습니다."""
    live = [i for i in items if i.decision != "silence"]
    for item in items:
        if item.decision == "silence":
            item.status = "silenced"

    # 오늘/이번 주/정보 순 안에서는 '긴급도(마감·담당·시프트)'가 먼저, LLM 우선순위는 tie-break.
    # 그래야 모델이 우선순위를 조금 다르게 매겨도 마감 D-1 공지가 항상 첫 카드에 옵니다.
    live.sort(key=lambda i: (DECISION_ORDER.get(i.decision, 9), -i.urgency, i.priority))
    limit = max(1, int(profile.preferences.briefing_style.max_items))
    selected = live[:limit]
    deferred = live[limit:]

    for item in selected:
        item.status = "selected"
        item.selection_note = ""
    for item in deferred:
        item.status = "deferred"
        item.selection_note = (
            f"표시 한도 {limit}건 초과 — {profile.preferences.briefing_style.detail} 모드"
        )
    return selected, deferred
