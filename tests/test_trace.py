"""trace — 형식, 비밀값 차단, 판단 흐름 기록."""

import json
from datetime import datetime

from agent.trace import TraceWriter, scrub


def test_scrub_removes_key_shapes():
    fake_google = "AIza" + "B" * 30
    fake_openai = "sk-" + "c" * 24
    text = f"key={fake_google} and {fake_openai} and api_key=abcd1234"
    out = scrub(text)
    assert fake_google not in out
    assert fake_openai not in out
    assert "abcd1234" not in out
    assert "[REDACTED]" in out


def test_trace_record_shape_and_jsonl(tmp_path):
    path = tmp_path / "run.jsonl"
    with TraceWriter(path, "run-1", "A — 간결") as trace:
        trace.record(
            event_id="evt-1",
            gate="relevance",
            decided="today",
            reason="마감 34시간",
            evidence=["notice-1302#L3-L5"],
            tool_calls=["read_notice(notice-1302)"],
            external_action={"type": "draft_post", "approval": "pending"},
            ts=datetime.fromisoformat("2026-12-11T08:30:00+09:00"),
        )
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    for key in ("ts", "run_id", "profile", "event_id", "gate", "decided", "reason",
                "evidence", "tool_calls", "external_action"):
        assert key in rec
    assert rec["external_action"]["approval"] == "pending"


def test_trace_never_contains_secret_like_values(tmp_path):
    path = tmp_path / "run2.jsonl"
    fake_key = "AIza" + "Z" * 35
    with TraceWriter(path, "run-2", "A") as trace:
        trace.record(event_id="e", gate="run", decided="start", reason=f"debug {fake_key}")
    text = path.read_text(encoding="utf-8")
    assert fake_key not in text
