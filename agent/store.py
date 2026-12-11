"""원문 저장소 — 읽기 전용 도구가 여기서 원문을 가져옵니다.

- 모든 문서는 `lines`(줄 목록)를 가지며, trace 의 evidence 는 `doc_id#L3-L5` 형식입니다.
- 같은 내용이 다른 id 로 다시 올라온 경우(재공지)를 잡기 위해 fingerprint 를 계산합니다.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .models import Event, Profile

_BRACKET_PREFIX = re.compile(r"^(?:\s*\[[^\]]{1,24}\])+\s*")


def normalize_text(text: str) -> str:
    """[재공지] 같은 앞머리 꼬리표와 공백 차이를 지워 내용만 비교합니다."""
    t = _BRACKET_PREFIX.sub("", text.strip())
    t = re.sub(r"\s+", " ", t)
    return t.strip().rstrip(".。!? ")


def fingerprint(doc: dict[str, Any]) -> str:
    lines = doc.get("lines") or []
    base = normalize_text(str(doc.get("title", ""))) + "\n" + "\n".join(
        normalize_text(str(x)) for x in lines
    )
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


class Store:
    """가상 데이터 저장소. 파일이 없으면 조용히 빈 저장소가 됩니다."""

    def __init__(self, store_dir: str | Path = "data/store") -> None:
        self.dir = Path(store_dir)
        self.meta: dict[str, Any] = {}
        self.docs: dict[str, dict[str, Any]] = {}
        self._load()

    # ------------------------------------------------------------------ load
    def _read_json(self, name: str) -> dict[str, Any]:
        path = self.dir / name
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if not k.startswith("_")}

    def _load(self) -> None:
        self.meta = self._read_json("store.json")
        for name in ("notices.json", "handovers.json", "shifts.json", "feeds.json"):
            for doc_id, doc in self._read_json(name).items():
                if isinstance(doc, dict):
                    self.docs[doc_id] = doc

    # ------------------------------------------------------------------ access
    @property
    def store_id(self) -> str:
        return str(self.meta.get("store", {}).get("store_id", "store-b"))

    @property
    def store_name(self) -> str:
        return str(self.meta.get("store", {}).get("name", "가상 스토어 B지점"))

    def people(self) -> dict[str, Any]:
        return self.meta.get("people", {})

    def channels(self) -> dict[str, str]:
        return self.meta.get("channels", {})

    def doc(self, doc_id: str) -> dict[str, Any] | None:
        return self.docs.get(doc_id)

    def lines(self, doc_id: str) -> list[str]:
        doc = self.doc(doc_id) or {}
        return [str(x) for x in (doc.get("lines") or [])]

    def slice_lines(self, doc_id: str, spec: str | None) -> list[str]:
        """'3-5' → 3,4,5번째 줄. 범위를 벗어나면 빈 목록."""
        all_lines = self.lines(doc_id)
        if not spec:
            return all_lines
        m = re.fullmatch(r"\s*L?(\d+)\s*(?:-\s*L?(\d+))?\s*", str(spec))
        if not m:
            return []
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if start < 1 or end < start or end > len(all_lines):
            return []
        return all_lines[start - 1 : end]

    def fingerprint_of(self, doc_id: str) -> str | None:
        doc = self.doc(doc_id)
        return fingerprint(doc) if doc else None

    # ------------------------------------------------------------------ events
    def load_events(self, events_dir: str | Path) -> list[Event]:
        d = Path(events_dir)
        if d.is_file():
            raw = json.loads(d.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else [raw]
        else:
            items = [
                json.loads(p.read_text(encoding="utf-8"))
                for p in sorted(d.glob("*.json"))
            ]
        events = [Event.model_validate(item) for item in items]
        return sorted(events, key=lambda e: e.received_at)

    # ------------------------------------------------------------------ helpers
    def my_shift(self, profile: Profile, date: str) -> dict[str, Any] | None:
        doc = self.doc(f"shift-{date}") or {}
        for entry in doc.get("entries", []):
            if entry.get("person") == profile.user.name:
                return entry
        return None

    def briefing_time(self, profile: Profile, date: str) -> str | None:
        """시프트 시작 - notify_before_minutes 로 브리핑 시각을 계산합니다."""
        entry = self.my_shift(profile, date)
        if not entry:
            return None
        hh, mm = (int(x) for x in str(entry["start"]).split(":"))
        total = hh * 60 + mm - profile.preferences.notify_before_minutes
        total = max(total, 0)
        return f"{total // 60:02d}:{total % 60:02d}"

    def is_duplicate(self, doc_id: str, alerted_ids: list[str]) -> tuple[bool, str | None]:
        fp = self.fingerprint_of(doc_id)
        if not fp:
            return False, None
        for other in alerted_ids:
            if other == doc_id:
                continue
            if self.fingerprint_of(other) == fp:
                return True, other
        return False, None


def load_profile(path: str | Path) -> Profile:
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Profile.model_validate(data)


def render_doc(doc: dict[str, Any], start_line: int = 1) -> str:
    """LLM이 읽는 원문 표현. 줄 번호를 붙여 근거 인용을 검증할 수 있게 합니다."""
    head = (
        f"{doc.get('doc_id')} | {doc.get('doc_type')} | rev{doc.get('revision')} | "
        f"{doc.get('status')} | scope={doc.get('scope')} | store={doc.get('store_id') or '-'} | "
        f"마감={doc.get('deadline') or '-'} | 작성={doc.get('author')} | {doc.get('posted_at')}"
    )
    lines = [f"{doc.get('doc_id')}#L{i}: {text}" for i, text in enumerate(doc.get("lines") or [], start_line)]
    extras: list[str] = []
    if doc.get("items"):
        for idx, item in enumerate(doc["items"], start=1):
            extras.append(
                f"  - 항목 {item.get('item_id')}(L{idx}) 카테고리={item.get('category')} "
                f"완료={item.get('done')} 추가된_revision={item.get('added_in_revision')}"
            )
    if doc.get("entries"):
        for entry in doc["entries"]:
            extras.append(
                f"  - 근무 {entry.get('person')} {entry.get('start')}~{entry.get('end')}"
                + (f" (변경 전 {entry['changed_from']['start']}~{entry['changed_from']['end']})"
                   if entry.get("changed_from") else "")
            )
    body = "\n".join([head, "---", "\n".join(lines)])
    if extras:
        body += "\n--- 메타\n" + "\n".join(extras)
    return body


def doc_deadline_hours(doc: dict[str, Any], now) -> float | None:
    from datetime import datetime

    raw = doc.get("deadline")
    if not raw:
        return None
    deadline = datetime.fromisoformat(raw)
    return (deadline - now).total_seconds() / 3600.0
