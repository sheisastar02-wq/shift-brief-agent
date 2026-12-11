"""관문 1·2 — 변화 감지와 침묵 판정(결정적, LLM 없음)."""

from datetime import datetime

import pytest

from agent import gates
from agent.judge import RuleJudge
from agent.replay import _make_item

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


def test_change_gate_passes_new_revision(store, profile_a, events):
    out = gates.gate_change(events["evt-2026-12-11-001"], store, profile_a)
    assert out.passed and out.decided == "continue"
    assert "notice-1302" in out.reason


def test_change_gate_silences_already_seen_revision(store, profile_a, events):
    out = gates.gate_change(events["evt-2026-12-11-009"], store, profile_a)
    assert not out.passed
    assert out.decided == "silence"
    assert "변화 없음" in out.reason


def test_silence_gate_blocks_duplicate_repost(store, profile_a, events):
    out = gates.gate_silence(events["evt-2026-12-11-005"], store, profile_a)
    assert not out.passed and out.decided == "silence"
    assert "중복" in out.reason and "notice-1275" in out.reason


def test_silence_gate_blocks_other_store(store, profile_a, events):
    out = gates.gate_silence(events["evt-2026-12-11-006"], store, profile_a)
    assert not out.passed
    assert "다른 지점" in out.reason and "store-c" in out.reason


def test_silence_gate_blocks_completed_handover(store, profile_a, events):
    out = gates.gate_silence(events["evt-2026-12-11-008"], store, profile_a)
    assert not out.passed
    assert "완료" in out.reason


def test_silence_gate_blocks_off_day(store, profile_a, events):
    profile_a.user.day_status = "휴무"
    out = gates.gate_silence(events["evt-2026-12-11-001"], store, profile_a)
    assert not out.passed
    assert "휴무" in out.reason


@pytest.mark.parametrize(
    "event_id",
    ["evt-2026-12-11-001", "evt-2026-12-11-002", "evt-2026-12-11-003", "evt-2026-12-11-004", "evt-2026-12-11-007"],
)
def test_five_core_events_reach_judgement(store, profile_a, events, event_id):
    assert gates.gate_change(events[event_id], store, profile_a).passed
    assert gates.gate_silence(events[event_id], store, profile_a).passed


def test_rule_judge_classifies_urgent_notice_as_today(store, profile_a, events):
    cand = gates.build_candidate(events["evt-2026-12-11-001"], store, profile_a, NOW)
    triage = RuleJudge().decide(cand, store, profile_a, NOW)
    assert triage.decision == "today"
    assert triage.priority == 1
    assert triage.needs_external_action and triage.external_kind == "notice_post"
    assert triage.evidence and triage.evidence[0].doc_id == "notice-1302"


def test_rule_judge_marks_far_deadline_as_info(store, profile_a, events):
    cand = gates.build_candidate(events["evt-2026-12-11-007"], store, profile_a, NOW)
    triage = RuleJudge().decide(cand, store, profile_a, NOW)
    assert triage.decision == "info"
    assert "다음 달" in triage.reason


def test_rule_judge_shift_change_recalculates_briefing(store, profile_a, events):
    cand = gates.build_candidate(events["evt-2026-12-11-003"], store, profile_a, NOW)
    triage = RuleJudge().decide(cand, store, profile_a, NOW)
    assert triage.decision == "today"
    assert "09:30" in triage.reason
    assert store.briefing_time(profile_a, "2026-12-11") == "08:30"


def test_evidence_is_verified_against_original(store, profile_a, events):
    cand = gates.build_candidate(events["evt-2026-12-11-001"], store, profile_a, NOW)
    triage = RuleJudge().decide(cand, store, profile_a, NOW)
    item = _make_item(cand, triage, store, profile_a, "rule")
    assert item.evidence_verified is True
    assert item.evidence and "3" in (item.evidence[0].lines or "")
