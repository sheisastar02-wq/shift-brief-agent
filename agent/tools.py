"""도구 — 원문은 전부 읽기 전용, 유일한 쓰기는 '초안 파일'뿐입니다.

게시(publish) 도구는 의도적으로 만들지 않았습니다. 외부로 나가는 행동을 구조적으로
불가능하게 두고, 초안은 사용자가 검토·승인한 뒤 직접 붙여넣습니다.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from langchain_core.tools import BaseTool, tool

from .models import ItemDecision, Profile
from .store import Store, render_doc

# --------------------------------------------------------------------------- 원장
class ToolLedger:
    """에이전트가 실제로 부른 도구를 순서대로 남깁니다(trace 의 tool_calls)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def record(self, name: str, args: dict[str, Any] | None = None, ok: bool = True, note: str = "") -> None:
        self.calls.append(
            {
                "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                "name": name,
                "args": _short(args or {}),
                "ok": ok,
                "note": note,
            }
        )

    def mark(self) -> int:
        return len(self.calls)

    def since(self, index: int) -> list[str]:
        return [f"{c['name']}({_args_text(c['args'])})" for c in self.calls[index:]]

    def since_records(self, index: int) -> list[dict[str, Any]]:
        return self.calls[index:]


def _short(args: dict[str, Any], limit: int = 120) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in args.items():
        text = str(v)
        out[k] = text if len(text) <= limit else text[: limit - 1] + "…"
    return out


def _args_text(args: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in args.items())


# --------------------------------------------------------------------------- 초안 저장
class DraftWriter:
    """초안은 파일로만 남습니다. 같은 파일명이 있으면 덮어쓰지 않고 번호를 붙입니다."""

    def __init__(self, drafts_dir: str | Path) -> None:
        self.dir = Path(drafts_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.written: list[Path] = []

    def safe_name(self, *parts: str) -> str:
        raw = "-".join(p for p in parts if p)
        cleaned = re.sub(r"[^0-9A-Za-z가-힣._-]+", "-", raw).strip("-")
        return cleaned[:80] or "draft"

    def write(self, slug: str, content: str) -> Path:
        base = self.safe_name(slug)
        path = self.dir / f"{base}.md"
        n = 2
        while path.exists():
            path = self.dir / f"{base}-{n}.md"
            n += 1
        path.write_text(content, encoding="utf-8")
        self.written.append(path)
        return path


# --------------------------------------------------------------------------- 읽기 도구
def _resolve_doc_id(doc_type: str, raw: str) -> str:
    """'notice-1302' / '2026-12-11' 둘 다 받아 실제 doc_id 로 맞춥니다."""
    text = str(raw).strip()
    if text in {"", "-"}:
        return ""
    if text.startswith(f"{doc_type}-"):
        return text
    if doc_type in {"notice", "handover"}:
        return text if text.startswith(doc_type) else f"{doc_type}-{text}"
    return f"{doc_type}-{text}"


def build_read_tools(store: Store, ledger: ToolLedger) -> list[BaseTool]:
    def _read(doc_type: str, raw_id: str) -> str:
        doc_id = _resolve_doc_id(doc_type, raw_id)
        doc = store.doc(doc_id) if doc_id else None
        if doc is None:
            ledger.record(f"read_{doc_type}", {"doc_id": raw_id}, ok=False, note="원문 없음")
            return f"원문 없음: {raw_id}. 이 문서는 읽을 수 없으므로 판단에 쓰지 마세요."
        ledger.record(f"read_{doc_type}", {"doc_id": doc_id})
        return render_doc(doc)

    @tool
    def read_notice(doc_id: str) -> str:
        """공지 원문을 줄 번호(예: notice-1302#L3)와 함께 읽는다. doc_id 예: 'notice-1302'. 읽기 전용."""
        return _read("notice", doc_id)

    @tool
    def read_handover(doc_id: str) -> str:
        """인수인계 노트 원문을 항목 메타(카테고리·완료·추가된 리비전)와 함께 읽는다. 예: 'handover-1209'. 읽기 전용."""
        return _read("handover", doc_id)

    @tool
    def read_shift(doc_id: str) -> str:
        """해당 날짜 근무표를 읽는다. doc_id 예: 'shift-2026-12-11' 또는 '2026-12-11'. 읽기 전용."""
        return _read("shift", doc_id)

    @tool
    def read_weather(doc_id: str) -> str:
        """해당 날짜 날씨 피드를 읽는다. doc_id 예: 'weather-2026-12-11' 또는 '2026-12-11'. 읽기 전용."""
        return _read("weather", doc_id)

    @tool
    def read_delivery(doc_id: str) -> str:
        """해당 날짜 물류 지연 알림을 읽는다. doc_id 예: 'delivery-2026-12-11' 또는 '2026-12-11'. 읽기 전용."""
        return _read("delivery", doc_id)

    @tool
    def search_notices(keyword: str) -> str:
        """공지 제목·본문에서 키워드를 찾아 doc_id·제목·게시일 목록을 돌려준다. 읽기 전용."""
        hits: list[str] = []
        for doc_id, doc in store.docs.items():
            if doc.get("doc_type") != "notice":
                continue
            haystack = str(doc.get("title", "")) + " " + " ".join(str(x) for x in doc.get("lines") or [])
            if keyword and keyword in haystack:
                hits.append(f"{doc_id} | {doc.get('title')} | {doc.get('posted_at')}")
        ledger.record("search_notices", {"keyword": keyword}, note=f"{len(hits)}건")
        return "\n".join(hits) if hits else "일치하는 공지 없음"

    return [read_notice, read_handover, read_shift, read_weather, read_delivery, search_notices]


def build_draft_tool(store: Store, writer: DraftWriter, ledger: ToolLedger) -> BaseTool:
    @tool
    def draft_post(channel: str, title: str, body: str, related_ids: list[str]) -> str:
        """매장 공지 '초안'을 파일로만 남긴다. 게시·전송은 하지 않는다(승인 후 사용자가 직접).

        Args:
            channel: 올릴 채널 이름 (예: 매장 단톡방)
            title: 공지 제목
            body: 공지 본문 (3~6줄, 한국어)
            related_ids: 근거 문서 id 목록
        """
        ts = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        related = ", ".join(related_ids or [])
        content = (
            f"# [초안] {title}\n\n"
            f"- 채널: {channel}\n"
            f"- 작성: {ts} (에이전트 초안 · 아직 게시되지 않음)\n"
            f"- 근거: {related}\n\n"
            f"{body.strip()}\n\n"
            "---\n"
            "이 파일은 초안입니다. 게시는 사용자가 내용을 확인한 뒤 직접 합니다.\n"
        )
        path = writer.write(f"{related_ids[0] if related_ids else 'draft'}-{title}", content)
        ledger.record("draft_post", {"channel": channel, "title": title, "path": str(path)})
        return f"초안 저장됨: {path} (게시 안 됨)"

    return draft_post


# --------------------------------------------------------------------------- 프롬프트
def _user_block(profile: Profile, shift: dict | None) -> str:
    style = profile.preferences.briefing_style
    shift_text = (
        f"{shift.get('start')}~{shift.get('end')}"
        + (
            f" (변경 전 {shift['changed_from']['start']}~{shift['changed_from']['end']})"
            if shift and shift.get("changed_from")
            else ""
        )
        if shift
        else "오늘 근무 정보 없음"
    )
    return f"""[사용자] {profile.user.name} / {profile.user.role} / {profile.user.store_name}
- 오늘 근무: {shift_text}
- 담당 카테고리: {', '.join(profile.user.categories) or '없음'}
- 오늘 상태: {profile.user.day_status}
- 브리핑 선호: 카드 {style.max_items}건 이내, {style.detail}, 근거 인용 {'포함' if style.include_quotes else '생략'}
- 목표: {'; '.join(profile.goals)}"""


RULES = """[판단 규칙]
1. 먼저 알맞은 읽기 도구로 원문을 확인하고, 인용할 줄을 evidence 에 남기세요.
   evidence 의 lines 는 원문에 붙은 줄 번호를 숫자-숫자로 적습니다(예: "3-5", 한 줄이면 "3").
   읽지 않은 줄을 인용하면 인용이 버려집니다.
   도구 인자 이름: 모두 doc_id 입니다 — read_notice(doc_id='notice-1302'), read_handover(doc_id='handover-1209'), read_shift(doc_id='shift-2026-12-11')
2. decision 은 다음 중 하나입니다.
   - today: 오늘 근무 중 처리해야 함 (마감 48시간 이내·내 지점 해당, 또는 내 담당 카테고리 항목, 또는 내 시프트 영향)
   - this_week: 이번 주 안에 하면 됨 (마감 7일 이내)
   - info: 정보만 — 마감이 다음 달 이후이거나 단순 참고
   - silence: 내 일과 무관해 알릴 이유가 없음
3. "담당 카테고리" 규칙은 **상품·진열·인수인계 항목**에만 적용합니다.
   전사·지점 공지(보안·시설·운영·행사·교육·물류)는 카테고리와 무관하며 마감과 내 근무 여부로 판단합니다.
   따라서 전 매장 대상 보안 공지처럼 모든 직원이 해야 하는 일은 내 담당 카테고리가 아니어도 today 입니다.
   반대로 상품/진열/인수인계 항목이 내 담당 밖이면 today 로 올리지 말고 info 로 두세요(이유에 '내 담당 밖' 명시).
4. 외부로 나가는 행동(공지 게시·회신)이 필요하면 needs_external_action=true, \
external_kind='notice_post', external_target='매장 단톡방' 으로 표시만 하세요. 게시는 절대 하지 않습니다.
5. action_steps 에는 오늘 실제로 할 동작을 1~3개, 짧은 한국어로 적으세요.
6. reason 은 한국어 한 문장으로, 왜 이 판단인지 근거(마감·담당·시프트)를 담아 적으세요.
7. priority 는 1(가장 급함)~5 입니다. 기준: 1 = 마감 48시간 이내(전사·지점 공지), \
2 = 오픈 전 처리할 내 담당 작업·시프트 변경, 3 = 이번 주 내, 4~5 = 정보.

[예시]
- 전 매장 PC 프로그램 삭제 공지, 마감 12/12 18:00, 인증샷 회신 → today(1), 외부 행동 필요
- 내 담당이 스킨케어뿐인데 인수인계에 선케어 테스터 교체 → info, 이유에 '내 담당 밖'
- 내 담당 스킨케어 인수인계 항목(POP 보충), 오픈 전 필요 → today(2)
- 1월 15일 마감 교육 안내 → info
- 이미 체크 완료된 인수인계 노트 → silence"""


def _candidate_block(candidate, idx: int | None = None) -> str:
    hours = candidate.hours_left
    deadline_text = f"마감까지 {hours:.1f}시간" if hours is not None else "마감 없음"
    signals = candidate.signals
    prefix = f"[후보 {idx}] " if idx is not None else ""
    return (
        f"{prefix}doc_id={candidate.doc_id} | 이벤트 {candidate.event.event_id} / {candidate.event.source} / {candidate.event.hint}\n"
        f"  제목: {candidate.title} (유형 {candidate.doc_type})\n"
        f"  신호: {deadline_text}, 범위={signals.get('scope')}, 내 지점 해당={signals.get('scope_mine')}, "
        f"담당 일치={candidate.category_match}, 신규 인수인계 항목={candidate.new_item_ids or '없음'}, "
        f"내 카테고리 밖 미완료 항목={signals.get('other_open_items') or '없음'}"
    )


def triage_prompt(candidate, profile: Profile, now: datetime, shift: dict | None) -> str:
    return f"""오늘은 {now:%Y-%m-%d}(금) {now:%H:%M} 이고, 매장 오픈은 10:00 입니다.

{_user_block(profile, shift)}

[후보 문서] 원문은 반드시 읽기 도구로 확인하세요.
{_candidate_block(candidate)}

{RULES}"""


def triage_batch_prompt(candidates, profile: Profile, now: datetime, shift: dict | None) -> str:
    blocks = "\n".join(_candidate_block(c, i + 1) for i, c in enumerate(candidates))
    return f"""오늘은 {now:%Y-%m-%d}(금) {now:%H:%M} 이고, 매장 오픈은 10:00 입니다.

{_user_block(profile, shift)}

[후보 문서 {len(candidates)}건] 각 원문은 반드시 읽기 도구로 확인하세요.
{blocks}

{RULES}

[출력] items 배열에 후보 {len(candidates)}건 각각을 doc_id 와 함께 담아 반환하세요. 후보를 빠뜨리거나 합치지 마세요."""


def draft_prompt(item: ItemDecision, profile: Profile, store: Store, now: datetime) -> str:
    return f"""오늘 {now:%Y-%m-%d} {now:%H:%M}, {profile.user.store_name} 매장 단톡방에 올릴 \
공지 '초안'을 만들어 주세요. 게시는 하지 않습니다. draft_post 도구로 파일만 남기세요.

[대상] {item.doc_id} — {item.title}
[판단 근거] {item.reason}
[할 일] {', '.join(item.action_steps) or '없음'}
[근거 줄] {', '.join(f"{e.doc_id}#L{e.lines}" if e.lines else e.doc_id for e in item.evidence)}

[작성 규칙]
- 채널: 매장 단톡방
- 제목: '[{profile.user.store_name}] ' 로 시작하는 30자 이내 한국어
- 본문: 3~5줄. 누가·무엇을·언제까지·어떻게 회신하는지가 한눈에 보이게.
- 이모지·과장 표현 없이 담백한 사내 공지 말투. 마감 시각과 회신 방법을 반드시 포함.
- related_ids 에 '{item.doc_id}' 를 넣으세요.
- 다른 도구로 원문을 다시 확인해도 좋지만, 파일 쓰기는 draft_post 만 사용하세요."""
