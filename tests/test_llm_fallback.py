"""LLM이 구조화 출력을 안 지켰을 때(텍스트 JSON만)도 판단이 살아남는지 확인."""

from datetime import datetime

from deepagents import create_deep_agent

from agent import gates
from agent.judge import LLMJudge, _json_from_text
from agent.models import TriageBatch
from agent.tools import ToolLedger, build_read_tools
from tests.fake_model import ScriptedChatModel, final_text

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


def test_json_in_text_is_parsed():
    text = '판단합니다.\n```json\n{"decision": "today", "priority": 1, "reason": "마감 임박"}\n```'
    parsed = _json_from_text(text)
    assert parsed["decision"] == "today"


def test_judge_falls_back_to_text_json(store, profile_a, events):
    payload = (
        '{"decision": "today", "priority": 1, "reason": "전사 공지 마감 34시간",'
        ' "evidence": [{"doc_id": "notice-1302", "lines": "3-5"}],'
        ' "needs_external_action": true, "external_kind": "notice_post",'
        ' "external_target": "매장 단톡방", "action_steps": ["삭제", "인증샷"]}'
    )
    ledger = ToolLedger()
    model = ScriptedChatModel(script=[final_text(payload)])
    agent = create_deep_agent(
        model=model,
        tools=build_read_tools(store, ledger),
        system_prompt="test",
        response_format=TriageBatch,
        name="triage-text",
    )
    judge = LLMJudge(agent, store, ledger, run_id="t")
    cand = gates.build_candidate(events["evt-2026-12-11-001"], store, profile_a, NOW)
    out = judge.decide(cand, profile_a, NOW)
    assert out.decision == "today"
    assert out.evidence[0].doc_id == "notice-1302"
