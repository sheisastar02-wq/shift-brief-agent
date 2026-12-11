"""Deep Agents 판단기 배선 — 구조화 출력·근거 검증(스크립트 모델로 결정적 검증)."""

from datetime import datetime

from deepagents import create_deep_agent

from agent import gates
from agent.judge import LLMJudge, validate_evidence
from agent.models import EvidenceRef, TriageBatch, TriageOutput
from agent.tools import ToolLedger, build_read_tools
from tests.fake_model import ScriptedChatModel, final_text, triage_call

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


def _make_judge(store, ledger, payload):
    batch_payload = {"items": [{"doc_id": "notice-1302", **payload}]}
    model = ScriptedChatModel(script=[triage_call(batch_payload), final_text("완료")])
    agent = create_deep_agent(
        model=model,
        tools=build_read_tools(store, ledger),
        system_prompt="test",
        response_format=TriageBatch,
        name="test-triage",
    )
    return LLMJudge(agent, store, ledger, run_id="test")


def test_llm_judge_reads_structured_response(store, profile_a, events):
    payload = {
        "decision": "today",
        "priority": 1,
        "reason": "전사 긴급 공지, 마감 12/12 18:00 — 오늘 처리",
        "evidence": [{"doc_id": "notice-1302", "lines": "3-5"}],
        "needs_external_action": True,
        "external_kind": "notice_post",
        "external_target": "매장 단톡방",
        "action_steps": ["대상 프로그램 삭제", "인증샷 촬영", "공지 댓글 회신"],
    }
    ledger = ToolLedger()
    judge = _make_judge(store, ledger, payload)
    cand = gates.build_candidate(events["evt-2026-12-11-001"], store, profile_a, NOW)

    out = judge.decide(cand, profile_a, NOW)

    assert isinstance(out, TriageOutput)
    assert out.decision == "today"
    assert out.evidence[0].doc_id == "notice-1302"


def test_judge_prompt_contains_personalization_signals(store, profile_a, events):
    from agent.tools import triage_prompt

    cand = gates.build_candidate(events["evt-2026-12-11-002"], store, profile_a, NOW)
    shift = store.my_shift(profile_a, "2026-12-11")
    prompt = triage_prompt(cand, profile_a, NOW, shift)
    assert "스킨케어" in prompt and "선케어" in prompt
    assert "카드 3건" in prompt
    assert "09:30" in prompt
    assert "게시는 절대 하지 않습니다" in prompt


def test_invalid_evidence_is_dropped(store):
    refs = [
        EvidenceRef(doc_id="notice-1302", lines="3-5"),
        EvidenceRef(doc_id="notice-9999", lines="1"),
        EvidenceRef(doc_id="notice-1302", lines="99-120"),
    ]
    valid, ok, quotes = validate_evidence(store, refs, include_quotes=True)
    assert [r.doc_id for r in valid] == ["notice-1302"]
    assert ok is True
    assert quotes and "12/12" in " ".join(quotes)


def test_no_valid_evidence_is_flagged(store):
    valid, ok, quotes = validate_evidence(store, [EvidenceRef(doc_id="nope", lines="1")], True)
    assert valid == [] and ok is False and quotes == []
