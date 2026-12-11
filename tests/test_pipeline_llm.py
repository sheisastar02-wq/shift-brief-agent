"""전체 경로 통합 — LLM 판단기와 초안·승인까지 스크립트 모델로 끝까지 돌려 봅니다.

실제 Gemini 키가 없어도 '판단 → 카드 → 승인 요청 → 승인/거절' 배선 전체를 검증합니다.
"""

import json
from pathlib import Path

import pytest
from deepagents import create_deep_agent
from langgraph.checkpoint.memory import InMemorySaver

from agent import agent_factory, replay
from agent.models import TriageBatch
from agent.replay import RunConfig, run
from agent.tools import DraftWriter, build_draft_tool, build_read_tools
from tests.fake_model import ScriptedChatModel, draft_call, final_text, triage_call

# 이벤트는 received_at 순으로 처리됩니다: 근무표 → 날씨 → 공지 → 인수인계 → 교육
TRIAGE_SCRIPT = [
    # shift
    {"decision": "today", "priority": 1, "reason": "내 시프트가 09:30 으로 30분 앞당겨져 출근 시각을 조정",
     "evidence": [{"doc_id": "shift-2026-12-11", "lines": "1"}], "action_steps": ["09:30까지 출근"]},
    # weather
    {"decision": "info", "priority": 4, "reason": "오후 강수·물류 지연 — CS 대비 정보",
     "evidence": [{"doc_id": "weather-2026-12-11", "lines": "2"}]},
    # notice-1302
    {"decision": "today", "priority": 1, "reason": "전사 긴급 공지, 마감 12/12 18:00 — 인증샷 회신 필요",
     "evidence": [{"doc_id": "notice-1302", "lines": "3-5"}],
     "needs_external_action": True, "external_kind": "notice_post", "external_target": "매장 단톡방",
     "action_steps": ["대상 프로그램 삭제", "인증샷 촬영", "공지 댓글 회신"]},
    # handover
    {"decision": "today", "priority": 2, "reason": "인수인계에서 내 담당 항목 h1·h2 오픈 전 처리 필요",
     "evidence": [{"doc_id": "handover-1209", "lines": "1-2"}], "action_steps": ["테스터 교체"]},
    # education
    {"decision": "info", "priority": 4, "reason": "마감이 다음 달 — 지금 행동 불필요",
     "evidence": [{"doc_id": "notice-1298", "lines": "3"}]},
]


@pytest.mark.parametrize("approval", ["approve", "reject"])
def test_full_llm_path(tmp_path, store, monkeypatch, approval):
    ledger_holder = {}

    # run() 은 내부에서 원장을 새로 만들므로, 패치 함수에서 store 만 넘기고 원장은 그대로 씁니다.
    def fake_triage(*, store, ledger, model=None, plan_tool=False):
        ledger_holder["ledger"] = ledger
        items = [{"doc_id": doc_id, **payload} for doc_id, payload in zip(
            ["shift-2026-12-11", "weather-2026-12-11", "notice-1302", "handover-1209", "notice-1298"],
            TRIAGE_SCRIPT,
        )]
        script = [triage_call({"items": items}), final_text("완료")]
        return create_deep_agent(
            model=ScriptedChatModel(script=script),
            tools=build_read_tools(store, ledger),
            system_prompt="test",
            response_format=TriageBatch,
            name="fake-triage",
        )

    def fake_draft(*, store, ledger, writer: DraftWriter, model=None):
        script = [
            draft_call(
                "[가상 스토어 B지점] PC 원격지원 프로그램 삭제·인증샷 회신 (12/12 18:00까지)",
                "12/12(토) 18:00까지 매장 PC에서 대상 프로그램을 삭제해 주세요.\n제어판 > 프로그램 제거 인증샷을 댓글로 올려 주세요.",
            ),
            final_text("초안을 남겼습니다."),
        ]
        return create_deep_agent(
            model=ScriptedChatModel(script=script),
            tools=[*build_read_tools(store, ledger), build_draft_tool(store, writer, ledger)],
            system_prompt="test",
            interrupt_on={"draft_post": True},
            checkpointer=InMemorySaver(),
            name="fake-draft",
        )

    monkeypatch.setattr(agent_factory, "build_triage_agent", fake_triage)
    monkeypatch.setattr(agent_factory, "build_draft_agent", fake_draft)
    # 초안 단계는 '키가 있는지'로 실행 여부를 정합니다. 여기서는 모델이 스크립트 모델이라
    # 실제 키가 필요 없으므로, 키 유무와 상관없이 같은 경로를 타도록 값을 채워 둡니다.
    monkeypatch.setattr(replay, "api_key", lambda: "test-key-not-used")

    cfg = RunConfig(
        profile="data/profiles/profile-a.yaml",
        out_root=str(tmp_path / "outputs"),
        traces_dir=str(tmp_path / "traces"),
        run_id=f"llm-{approval}",
        judge="llm",
        approval=approval,
        reject_reason="점장님이 이미 공지함 — 중복 게시 안 함",
    )
    result = run(cfg)

    briefing = result.briefing_path.read_text(encoding="utf-8")
    assert "오늘 처리" in briefing
    assert "notice-1302" in briefing

    decision = json.loads(result.decision_path.read_text(encoding="utf-8"))
    assert decision["judge"] == "llm"
    assert decision["summary"]["items"] == 5
    assert all(i["judged_by"] == "llm" for i in decision["items"])

    records = [json.loads(l) for l in result.trace_path.read_text(encoding="utf-8").splitlines()]
    approval_gates = [r for r in records if r["gate"] == "approval"]
    assert any(r["decided"] == "pending" for r in approval_gates)

    draft_files = list((result.out_dir / "drafts").glob("*.md"))
    if approval == "approve":
        assert any(r["decided"] == "approve" for r in approval_gates)
        assert len(draft_files) == 1
        assert "승인됨" in briefing
    else:
        assert any(r["decided"] == "reject" for r in approval_gates)
        assert draft_files == []
        assert "거절" in briefing
