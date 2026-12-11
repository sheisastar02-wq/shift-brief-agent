"""결과물 렌더링 — briefing.md(카드)와 decision.json(모든 판단·사유)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .judge import evidence_label
from .models import ItemDecision, Profile
from .store import Store

__all__ = ["fmt_dt", "render_briefing", "build_decision"]

_WEEKDAY = ["월", "화", "수", "목", "금", "토", "일"]


def fmt_dt(value: str | None) -> str:
    if not value:
        return "-"
    dt = datetime.fromisoformat(value)
    return f"{dt.month}/{dt.day}({_WEEKDAY[dt.weekday()]}) {dt:%H:%M}"


def _evidence_text(store: Store, item: ItemDecision) -> str:
    parts: list[str] = []
    for ref in item.evidence:
        doc = store.doc(ref.doc_id) or {}
        where = evidence_label(ref.doc_id, ref.lines)
        author = doc.get("author") or ""
        posted = fmt_dt(doc.get("posted_at"))
        parts.append(f"{where} ({author}, {posted})")
    return " · ".join(parts) if parts else "근거 없음"


def _card(index: int, item: ItemDecision, store: Store, profile: Profile, approval: dict | None) -> list[str]:
    doc = store.doc(item.doc_id) or {}
    style = profile.preferences.briefing_style
    deadline = f" · 마감 {fmt_dt(doc.get('deadline'))}" if doc.get("deadline") else ""
    out = [f"{index}. **{item.title}**{deadline}"]
    out.append(f"   - 왜: {item.reason}")
    if item.action_steps:
        steps = " ".join(f"{chr(0x2460 + i)} {s}" for i, s in enumerate(item.action_steps[:4]))
        out.append(f"   - 할 일: {steps}")
    out.append(f"   - 근거: {_evidence_text(store, item)}" + ("" if item.evidence_verified else " *(근거 검증 실패)*"))
    if style.include_quotes and item.quotes:
        for quote in item.quotes[:3]:
            out.append(f'   > 원문: "{quote}"')
    if approval:
        status = approval.get("status")
        if status == "approved":
            out.append(f"   - 초안: 승인됨 → `{approval.get('path')}` (게시는 직접)")
        elif status == "rejected":
            out.append(f"   - 초안: 거절 → 폐기 (사유: {approval.get('reason')})")
        else:
            out.append(f"   - 초안: {status}")
    return out


def render_briefing(
    *,
    store: Store,
    profile: Profile,
    now: datetime,
    briefing_time: str | None,
    shift: dict[str, Any] | None,
    selected: list[ItemDecision],
    deferred: list[ItemDecision],
    silenced: list[dict[str, str]],
    approvals: dict[str, dict[str, Any]],
    run_id: str,
) -> str:
    weekday = _WEEKDAY[now.weekday()]
    shift_text = ""
    if shift:
        shift_text = f"근무 {shift.get('start')}~{shift.get('end')}"
        changed = shift.get("changed_from")
        if changed:
            shift_text += f" (변경 전 {changed.get('start')}~{changed.get('end')})"

    style = profile.preferences.briefing_style
    head = [
        f"# 오픈 전 브리핑 — {profile.user.store_name}",
        "",
        f"**{now:%Y-%m-%d} ({weekday})** · {shift_text} · 브리핑 {briefing_time or '-'} · "
        f"프로필 {profile.version}",
        "_가상 데이터 데모입니다. 매장·인물·수치·공지는 모두 허구입니다._",
        "",
    ]

    today = [i for i in selected if i.decision == "today"]
    week = [i for i in selected if i.decision == "this_week"]
    info = [i for i in selected if i.decision == "info"]

    lines: list[str] = []
    if today:
        lines.append(f"## 오늘 처리 {len(today)}건")
        for n, item in enumerate(today, start=1):
            lines.extend(_card(n, item, store, profile, approvals.get(item.doc_id)))
        lines.append("")
    if week:
        lines.append(f"## 이번 주 안 {len(week)}건")
        for n, item in enumerate(week, start=len(today) + 1):
            lines.extend(_card(n, item, store, profile, approvals.get(item.doc_id)))
        lines.append("")
    if info:
        lines.append(f"## 참고 {len(info)}건")
        for n, item in enumerate(info, start=len(today) + len(week) + 1):
            lines.extend(_card(n, item, store, profile, approvals.get(item.doc_id)))
        lines.append("")
    if not selected:
        lines.extend(["## 오늘 알릴 것 없음", "새로 처리할 일이 없습니다. 조용히 넘어갑니다.", ""])

    if deferred or silenced:
        lines.append(f"## 보류·침묵 {len(deferred) + len(silenced)}건")
        for item in deferred:
            lines.append(f"- `{item.doc_id}` {item.title} — {item.selection_note} (판단: {item.decision})")
        for item in silenced:
            lines.append(f"- `{item['doc_id']}` — {item['reason']}")
        lines.append("")

    lines.append("---")
    lines.append(f"실행 기록: `traces/{run_id}.jsonl` · 판단 상세: `decision.json`")
    return "\n".join(head + lines)


def build_decision(
    *,
    run_id: str,
    store: Store,
    profile: Profile,
    now: datetime,
    briefing_time: str | None,
    shift: dict[str, Any] | None,
    items: list[ItemDecision],
    deferred: list[ItemDecision],
    silenced: list[dict[str, str]],
    approvals: dict[str, dict[str, Any]],
    trace_counts: dict[str, int],
    judge_mode: str,
    model: str | None = None,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "generated_at": now.isoformat(),
        "profile": {
            "file": profile.version,
            "max_items": profile.preferences.briefing_style.max_items,
            "detail": profile.preferences.briefing_style.detail,
            "include_quotes": profile.preferences.briefing_style.include_quotes,
            "categories": profile.user.categories,
            "day_status": profile.user.day_status,
        },
        "briefing_time": briefing_time,
        "shift": shift,
        "judge": judge_mode,
        "model": model if judge_mode == "llm" else "rule",
        "summary": {
            "items": len(items),
            "selected": len([i for i in items if i.status == "selected"]),
            "deferred": len(deferred),
            "silenced": len(silenced),
            "approvals": len(approvals),
            "trace_records": trace_counts,
        },
        "items": [i.model_dump(mode="json") for i in items],
        "deferred": [i.model_dump(mode="json") for i in deferred],
        "silences": silenced,
        "approvals": approvals,
    }
