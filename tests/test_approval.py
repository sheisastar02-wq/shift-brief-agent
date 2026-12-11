"""관문 5 — 승인/거절. LLM 없이 스크립트 모델로 실제 interrupt·resume 경로를 검증합니다."""

import json
from datetime import datetime

from deepagents import create_deep_agent
from langgraph.checkpoint.memory import InMemorySaver

from agent.approval import AutoApprove, AutoReject
from agent.models import EvidenceRef, ItemDecision
from agent.replay import _run_draft
from agent.tools import DraftWriter, ToolLedger, build_draft_tool, build_read_tools
from agent.trace import TraceWriter
from tests.fake_model import ScriptedChatModel, draft_call, final_text

NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


def _item() -> ItemDecision:
    return ItemDecision(
        event_id="evt-2026-12-11-001",
        doc_id="notice-1302",
        doc_type="notice",
        title="[긴급] 매장 PC 원격지원 프로그램 삭제 요청",
        decision="today",
        priority=1,
        reason="전사 긴급 공지, 마감 34시간",
        evidence=[EvidenceRef(doc_id="notice-1302", lines="3-5")],
        evidence_verified=True,
        needs_external_action=True,
        external_kind="notice_post",
        external_target="매장 단톡방",
        action_steps=["삭제 후 인증샷 회신"],
    )


def _agent(store, ledger, writer):
    model = ScriptedChatModel(
        script=[
            draft_call(
                "[가상 스토어 B지점] PC 원격지원 프로그램 삭제·인증샷 회신 (12/12 18:00까지)",
                "12/12(토) 18:00까지 매장 PC에서 대상 프로그램을 삭제해 주세요.\n제어판 > 프로그램 제거 화면 인증샷을 이 글 댓글로 올려 주세요.",
            ),
            final_text("초안을 파일로 남겼습니다."),
        ]
    )
    return create_deep_agent(
        model=model,
        tools=[*build_read_tools(store, ledger), build_draft_tool(store, writer, ledger)],
        system_prompt="test",
        interrupt_on={"draft_post": True},
        checkpointer=InMemorySaver(),
        name="test-draft",
    )


def _run(tmp_path, store, profile_a, policy):
    ledger = ToolLedger()
    writer = DraftWriter(tmp_path / "drafts")
    trace = TraceWriter(tmp_path / "trace.jsonl", "test-run", profile_a.version)
    agent = _agent(store, ledger, writer)
    result = _run_draft(
        _item(),
        store=store,
        profile=profile_a,
        now=NOW,
        ledger=ledger,
        writer=writer,
        trace=trace,
        run_id="test-run",
        policy=policy,
        model=None,
        agent=agent,
    )
    trace.close()
    records = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    return result, list((tmp_path / "drafts").glob("*.md")), records


def test_approve_keeps_draft_file(tmp_path, store, profile_a):
    result, files, records = _run(tmp_path, store, profile_a, AutoApprove())
    assert result["status"] == "approved"
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert "초안" in content and "게시" in content
    gates_seen = [r["decided"] for r in records if r["gate"] == "approval"]
    assert "pending" in gates_seen and "approve" in gates_seen


def test_reject_discards_draft_and_records_reason(tmp_path, store, profile_a):
    reason = "점장님이 어제 이미 단톡에 올리셨어 — 중복 게시 안 함"
    result, files, records = _run(tmp_path, store, profile_a, AutoReject(reason))
    assert result["status"] == "rejected"
    assert files == [] or len(files) == 0
    assert result["reason"] == reason

    reject_rec = [r for r in records if r["gate"] == "approval" and r["decided"] == "reject"]
    assert reject_rec, "거절 판단이 trace 에 남아야 합니다"
    assert reason in reject_rec[0]["reason"]
    assert reject_rec[0]["external_action"]["approval"] == "rejected"
    assert reject_rec[0]["external_action"]["files_created"] == []


def test_interrupt_happens_before_any_file_write(tmp_path, store, profile_a):
    """승인 전에는 draft_post 가 실행되지 않아 파일이 생기지 않아야 합니다."""
    result, files, records = _run(tmp_path, store, profile_a, AutoReject("테스트 거절"))
    pending = [r for r in records if r["gate"] == "approval" and r["decided"] == "pending"]
    assert pending, "승인 요청 기록이 있어야 합니다"
    assert pending[0]["external_action"]["approval"] == "pending"
    assert files == []
