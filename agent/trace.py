"""trace 기록 — 한 줄 = 한 판단.

설계서 §6 의 형식을 그대로 따르고, 어떤 경우에도 비밀값이 들어가지 않도록 씻어냅니다.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import api_key
from .models import TraceRecord

# 흔한 키 모양(Google·OpenAI·OAuth 토큰 등)을 지웁니다.
_KEY_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"ya29\.[0-9A-Za-z\-_]+"),
    re.compile(r"(?i)(api[_-]?key|token|secret)\s*[=:]\s*\S+"),
]


def scrub(obj: Any) -> Any:
    """문자열 안의 비밀값 모양을 [REDACTED] 로 바꿉니다(값 자체는 읽지 않습니다)."""
    key = api_key()
    if isinstance(obj, str):
        text = obj
        if key and len(key) >= 6:
            text = text.replace(key, "[REDACTED]")
        for pattern in _KEY_PATTERNS:
            text = pattern.sub("[REDACTED]", text)
        return text
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj


class TraceWriter:
    def __init__(self, path: str | Path, run_id: str, profile: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.profile = profile
        self.count = 0
        self._fh = self.path.open("w", encoding="utf-8")

    def write(self, record: TraceRecord) -> None:
        payload = scrub(record.model_dump(mode="json"))
        self._fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._fh.flush()
        self.count += 1

    def record(self, *, event_id: str, gate: str, decided: str, reason: str,
               evidence: list[str] | None = None, tool_calls: list[str] | None = None,
               external_action: dict[str, Any] | None = None,
               detail: dict[str, Any] | None = None, ts: datetime | None = None) -> TraceRecord:
        rec = TraceRecord(
            ts=ts or datetime.now().astimezone(),
            run_id=self.run_id,
            profile=self.profile,
            event_id=event_id,
            gate=gate,  # type: ignore[arg-type]
            decided=decided,
            reason=reason,
            evidence=evidence or [],
            tool_calls=tool_calls or [],
            external_action=external_action,
            detail=detail or {},
        )
        self.write(rec)
        return rec

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()
