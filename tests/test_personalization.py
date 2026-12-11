"""개인화 — 같은 이벤트, 프로필 두 개. 값 두 개만 바꿨을 때 결과가 달라지는지 검증."""

from datetime import datetime

from agent import gates
from agent.judge import RuleJudge
from agent.replay import _make_item

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


def _items(store, profile, events):
    items = []
    for event in events.values():
        if not gates.gate_change(event, store, profile).passed:
            continue
        if not gates.gate_silence(event, store, profile).passed:
            continue
        cand = gates.build_candidate(event, store, profile, NOW)
        triage = RuleJudge().decide(cand, store, profile, NOW)
        items.append(_make_item(cand, triage, store, profile, "rule"))
    return items


def test_profile_a_caps_at_three_cards(store, profile_a, events):
    items = _items(store, profile_a, events)
    selected, deferred = gates.select_items(items, profile_a)
    assert len(selected) == 3
    assert deferred, "간결 모드에서는 나머지가 보류로 기록되어야 합니다"
    assert all(i.status == "selected" for i in selected)


def test_profile_b_shows_five_cards_with_quotes(store, profile_b, events):
    items = _items(store, profile_b, events)
    selected, deferred = gates.select_items(items, profile_b)
    assert len(selected) == 5
    assert not deferred
    quoted = [i for i in selected if i.quotes]
    assert quoted, "상세 모드는 근거 인용을 포함해야 합니다"


def test_category_change_changes_handover_actions(store, profile_a, profile_b, events):
    a_items = {i.doc_id: i for i in _items(store, profile_a, events)}
    b_items = {i.doc_id: i for i in _items(store, profile_b, events)}

    a_handover = a_items["handover-1209"]
    b_handover = b_items["handover-1209"]

    # A는 스킨케어+선케어 → 테스터(h1)·미스트(h2) 모두 내 일
    a_steps = " ".join(a_handover.action_steps)
    b_steps = " ".join(b_handover.action_steps)
    assert "테스터" in a_steps and "미스트" in a_steps
    # B는 스킨케어만 → 미스트(h2)만 내 일, 테스터(h1)은 담당 밋
    assert "미스트" in b_steps
    assert "테스터" not in b_steps
    assert "담당 밖" in b_handover.reason


def test_same_events_same_silences(store, profile_a, profile_b, events):
    for event in events.values():
        a = gates.gate_silence(event, store, profile_a)
        b = gates.gate_silence(event, store, profile_b)
        assert a.passed == b.passed, event.event_id
