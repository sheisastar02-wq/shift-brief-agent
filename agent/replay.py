"""실행 진입점 — 이벤트 재생 → 5단계 관문 → 카드·초안·승인 → trace.

```
python -m agent.replay --events data/events/2026-12-11 \
  --profile data/profiles/profile-a.yaml --approval approve
```
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from langgraph.types import Command

from . import gates
from .approval import build_policy
from .config import api_key, load_dotenv
from .judge import LLMJudge, RuleJudge, format_evidence, server_evidence, validate_evidence
from .models import Candidate, ItemDecision, Profile, TriageOutput
from .render import build_decision, render_briefing
from .store import Store, load_profile
from .tools import DraftWriter, ToolLedger, draft_prompt
from .trace import TraceWriter

DEFAULT_NOW = datetime.fromisoformat("2026-12-11T08:30:00+09:00")


@dataclass
class RunConfig:
    events: str = "data/events/2026-12-11"
    profile: str = "data/profiles/profile-a.yaml"
    store_dir: str = "data/store"
    out_root: str = "outputs"
    traces_dir: str = "traces"
    now: datetime = DEFAULT_NOW
    judge: str = "auto"          # auto | llm | rule
    approval: str = "approve"    # approve | reject | ask
    reject_reason: str | None = None
    model: str | None = None
    run_id: str | None = None
    plan_tool: bool = False
    draft: bool = True
    print_prompts: bool = False
    overwrite: bool = True  # 같은 run_id 재실행 시 그 실행의 초안을 새로 만듭니다


@dataclass
class RunResult:
    run_id: str
    out_dir: Path
    briefing_path: Path
    decision_path: Path
    trace_path: Path
    summary: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _interrupts(result: Any) -> list[dict[str, Any]]:
    raw: Any = None
    if isinstance(result, dict):
        raw = result.get("__interrupt__")
    if not raw:
        raw = getattr(result, "interrupts", None)
    if not raw:
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        value = getattr(item, "value", None)
        if value is None and isinstance(item, dict):
            value = item.get("value", item)
        out.append(value or {})
    return out


def _make_item(candidate: Candidate, triage: TriageOutput, store: Store,
               profile: Profile, judged_by: str) -> ItemDecision:
    include_quotes = profile.preferences.briefing_style.include_quotes
    evidence, verified, quotes = validate_evidence(store, triage.evidence, include_quotes)
    origin = "rule" if judged_by == "rule" else "llm"
    reason = triage.reason.strip()
    if triage.decision != "silence" and not verified:
        # LLM이 근거 줄을 주지 않았거나 검증에 실패 → 원문에서 서버가 보강
        fallback = server_evidence(candidate, store)
        if fallback:
            evidence, verified, quotes = validate_evidence(store, fallback, include_quotes)
            origin = "server"
            reason += " (근거 줄은 원문에서 서버가 확인)"
    return ItemDecision(
        event_id=candidate.event.event_id,
        doc_id=candidate.doc_id,
        doc_type=candidate.doc_type,
        title=candidate.title,
        decision=triage.decision,
        priority=int(triage.priority),
        reason=reason,
        evidence=evidence,
        evidence_verified=verified,
        evidence_origin=origin,  # type: ignore[arg-type]
        quotes=quotes,
        needs_external_action=bool(triage.needs_external_action) and triage.external_kind != "none",
        external_kind=str(triage.external_kind),
        external_target=triage.external_target,
        action_steps=[s for s in triage.action_steps if str(s).strip()][:4],
        judged_by=judged_by,  # type: ignore[arg-type]
        urgency=candidate.urgency,
    )


def _run_draft(
    item: ItemDecision,
    *,
    store: Store,
    profile: Profile,
    now: datetime,
    ledger: ToolLedger,
    writer: DraftWriter,
    trace: TraceWriter,
    run_id: str,
    policy,
    model: str | None,
    agent: Any = None,
) -> dict[str, Any]:
    if agent is None:
        from .agent_factory import build_draft_agent

        agent = build_draft_agent(store=store, ledger=ledger, writer=writer, model=model)
    config = {"configurable": {"thread_id": f"{run_id}-draft-{item.doc_id}"}}
    mark = ledger.mark()
    payload = {"messages": [{"role": "user", "content": draft_prompt(item, profile, store, now)}]}
    result: Any = None
    last_error: Exception | None = None
    for attempt in range(3):  # 레이트리밋(429) 등 일시 오류는 짧게 쉬고 재시도
        try:
            result = agent.invoke(payload, config)
            break
        except Exception as exc:
            last_error = exc
            time.sleep(8 * (attempt + 1))
    if result is None:
        raise RuntimeError(f"초안 생성 실패: {type(last_error).__name__}") from last_error
    tool_calls = ledger.since(mark)
    interrupts = _interrupts(result)

    if not interrupts:
        trace.record(
            event_id=item.event_id,
            gate="approval",
            decided="no_request",
            reason="모델이 초안을 만들지 않아 승인 요청이 없었음",
            tool_calls=tool_calls,
            detail={"doc_id": item.doc_id},
        )
        return {"status": "no_request", "doc_id": item.doc_id}

    request = interrupts[0]
    action = (request.get("action_requests") or [{}])[0]
    args = action.get("args") or {}
    trace.record(
        event_id=item.event_id,
        gate="approval",
        decided="pending",
        reason="외부 행동(공지 게시) 전 승인 요청 — 초안만 생성, 게시 도구 없음",
        tool_calls=tool_calls,
        external_action={
            "type": "draft_post",
            "approval": "pending",
            "channel": args.get("channel"),
            "title": args.get("title"),
        },
        detail={"doc_id": item.doc_id, "draft_preview": (args.get("body") or "")[:400]},
    )

    decision, reason = policy.decide(request)
    written_before = len(writer.written)

    if decision == "approve":
        agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
        new_files = writer.written[written_before:]
        path = str(new_files[-1]) if new_files else None
        trace.record(
            event_id=item.event_id,
            gate="approval",
            decided="approve",
            reason="사용자 승인 — 초안 파일 유지(게시는 사용자가 직접)",
            tool_calls=ledger.since(mark),
            external_action={"type": "draft_post", "approval": "approved", "path": path},
            detail={"doc_id": item.doc_id},
        )
        return {
            "status": "approved",
            "doc_id": item.doc_id,
            "path": path,
            "channel": args.get("channel"),
            "title": args.get("title"),
            "body": args.get("body"),
        }

    agent.invoke(Command(resume={"decisions": [{"type": "reject", "message": reason}]}), config)
    leaked = writer.written[written_before:]
    trace.record(
        event_id=item.event_id,
        gate="approval",
        decided="reject",
        reason=f"사용자 거절 — 초안 폐기: {reason}",
        tool_calls=ledger.since(mark),
        external_action={
            "type": "draft_post",
            "approval": "rejected",
            "discarded": True,
            "files_created": [str(p) for p in leaked],
        },
        detail={"doc_id": item.doc_id, "rejected_body": args.get("body")},
    )
    return {
        "status": "rejected",
        "doc_id": item.doc_id,
        "reason": reason,
        "title": args.get("title"),
        "body": args.get("body"),
    }


# --------------------------------------------------------------------------- main run
def run(cfg: RunConfig) -> RunResult:
    load_dotenv()
    store = Store(cfg.store_dir)
    profile = load_profile(cfg.profile)
    events = store.load_events(cfg.events)
    now = cfg.now

    run_id = cfg.run_id or f"{now:%Y%m%d-%H%M}-{Path(cfg.profile).stem}"
    out_dir = Path(cfg.out_root) / run_id
    if cfg.overwrite and (out_dir / "drafts").is_dir():
        # 재실행: 같은 run_id 의 이전 초안은 이번 실행 결과로 대체됩니다(다른 run_id 는 건드리지 않음).
        shutil.rmtree(out_dir / "drafts", ignore_errors=True)
    (out_dir / "drafts").mkdir(parents=True, exist_ok=True)
    trace = TraceWriter(Path(cfg.traces_dir) / f"{run_id}.jsonl", run_id, profile.version)
    ledger = ToolLedger()
    writer = DraftWriter(out_dir / "drafts")

    # 3단계 판단기 선택
    judge_mode = cfg.judge
    if judge_mode == "auto":
        judge_mode = "llm" if api_key() else "rule"
    judge: Any
    if judge_mode == "llm":
        from .agent_factory import build_triage_agent

        agent = build_triage_agent(store=store, ledger=ledger, model=cfg.model, plan_tool=cfg.plan_tool)
        judge = LLMJudge(agent, store, ledger, run_id=run_id)
    else:
        judge = RuleJudge()

    trace.record(
        event_id="-",
        gate="run",
        decided="start",
        reason=f"이벤트 {len(events)}건 재생 시작 (판단기={judge_mode}, 승인정책={cfg.approval})",
        detail={
            "profile": Path(cfg.profile).name,
            "now": now.isoformat(),
            "model": (cfg.model or "gemini-3.5-flash") if judge_mode == "llm" else "rule",
        },
    )

    candidates: list[Candidate] = []
    silenced: list[dict[str, str]] = []

    # ---------------------------------------------------------------- 관문 1·2
    for event in events:
        change = gates.gate_change(event, store, profile)
        trace.record(
            event_id=event.event_id,
            gate="change",
            decided="continue" if change.passed else change.decided,
            reason=change.reason,
            evidence=change.evidence,
            tool_calls=change.tool_calls,
        )
        if not change.passed:
            if change.decided == "silence":
                silenced.append({"event_id": event.event_id, "doc_id": event.ref.doc_id,
                                 "gate": "change", "reason": change.reason})
            continue

        silence = gates.gate_silence(event, store, profile)
        trace.record(
            event_id=event.event_id,
            gate="silence",
            decided=silence.decided,
            reason=silence.reason,
            evidence=silence.evidence,
            tool_calls=silence.tool_calls,
        )
        if not silence.passed:
            silenced.append({"event_id": event.event_id, "doc_id": event.ref.doc_id,
                             "gate": "silence", "reason": silence.reason})
            continue

        candidate = gates.build_candidate(event, store, profile, now)
        candidates.append(candidate)
        if cfg.print_prompts:
            from .tools import triage_prompt

            print(f"\n===== [PROMPT] {candidate.event.event_id} → Deep Agents =====\n"
                  + triage_prompt(candidate, profile, now, store.my_shift(profile, f"{now:%Y-%m-%d}")))

    # ---------------------------------------------------------------- 관문 3·4
    # LLM 판단기는 후보를 한 번에 묶어 호출합니다(호출 수·지연·레이트리밋 위험 감소).
    batch_results: dict[str, Any] = {}
    batch_calls: list[str] = []
    if judge_mode == "llm" and candidates:
        try:
            batch_results = judge.decide_many(candidates, profile, now)
            batch_calls = judge.last_tool_calls
        except Exception as exc:
            batch_results = {}
            trace.record(
                event_id="-",
                gate="run",
                decided="fallback",
                reason=f"LLM 묶음 판단 실패({type(exc).__name__}) — 후보별 규칙 판단으로 대체",
            )

    items: list[ItemDecision] = []
    for candidate in candidates:
        judged_by = judge_mode
        try:
            if judge_mode == "llm":
                triage = batch_results.get(candidate.doc_id)
                if triage is None:
                    raise RuntimeError("묶음 판단에 이 후보가 없음")
                tool_calls = [c for c in batch_calls if candidate.doc_id in c] or batch_calls
            else:
                mark = ledger.mark()
                triage = judge.decide(candidate, store, profile, now)
                tool_calls = ledger.since(mark)
        except Exception as exc:  # LLM 실패 → 규칙 판단으로 대체(조용히 멈추지 않음)
            judged_by = "rule"
            triage = RuleJudge().decide(candidate, store, profile, now)
            tool_calls = []
            trace.record(
                event_id=candidate.event.event_id,
                gate="relevance",
                decided="fallback",
                reason=f"LLM 판단 실패({type(exc).__name__}) — 규칙 판단으로 대체",
            )

        item = _make_item(candidate, triage, store, profile, judged_by)
        items.append(item)
        trace.record(
            event_id=candidate.event.event_id,
            gate="relevance",
            decided=item.decision,
            reason=item.reason,
            evidence=format_evidence(store, item.evidence),
            tool_calls=tool_calls,
            external_action=(
                {"type": item.external_kind, "approval": "needed", "target": item.external_target}
                if item.needs_external_action else None
            ),
            detail={
                "doc_id": item.doc_id,
                "judged_by": judged_by,
                "priority": item.priority,
                "urgency": item.urgency,
                "evidence_verified": item.evidence_verified,
            },
        )

    # ---------------------------------------------------------------- 관문 4(선정)
    selected, deferred = gates.select_items(items, profile)
    for item in items:
        trace.record(
            event_id=item.event_id,
            gate="classify",
            decided=item.status,
            reason=item.selection_note or f"{item.decision} · priority {item.priority}",
            detail={"doc_id": item.doc_id},
        )

    # ---------------------------------------------------------------- 관문 5(승인)
    approvals: dict[str, dict[str, Any]] = {}
    draft_targets = [
        i for i in selected if i.decision == "today" and i.needs_external_action
    ]
    if cfg.draft and draft_targets and judge_mode != "llm":
        trace.record(
            event_id="-",
            gate="approval",
            decided="skipped",
            reason="규칙 모드 — 초안·승인 단계 생략(초안 작성은 LLM 판단 모드에서 실행). 카드는 그대로 사용 가능",
            detail={"targets": [i.doc_id for i in draft_targets]},
        )
    elif cfg.draft and not api_key():
        trace.record(
            event_id="-",
            gate="approval",
            decided="skipped",
            reason="API 키 없음 — 초안·승인 단계 생략",
            detail={"targets": [i.doc_id for i in draft_targets]},
        )
    elif cfg.draft:
        policy = build_policy(cfg.approval, cfg.reject_reason)
        for item in draft_targets:
            try:
                approvals[item.doc_id] = _run_draft(
                    item,
                    store=store,
                    profile=profile,
                    now=now,
                    ledger=ledger,
                    writer=writer,
                    trace=trace,
                    run_id=run_id,
                    policy=policy,
                    model=cfg.model,
                )
            except Exception as exc:  # 초안 실패가 나머지 판단을 망가뜨리지 않게
                approvals[item.doc_id] = {
                    "status": "error",
                    "doc_id": item.doc_id,
                    "reason": f"초안 단계 실패: {type(exc).__name__}",
                }
                trace.record(
                    event_id=item.event_id,
                    gate="approval",
                    decided="error",
                    reason=f"초안 단계 실패 — {type(exc).__name__}. 카드는 그대로 사용할 수 있음",
                    detail={"doc_id": item.doc_id},
                )

    # ---------------------------------------------------------------- 결과물
    shift = store.my_shift(profile, f"{now:%Y-%m-%d}")
    briefing_time = store.briefing_time(profile, f"{now:%Y-%m-%d}")
    briefing = render_briefing(
        store=store,
        profile=profile,
        now=now,
        briefing_time=briefing_time,
        shift=shift,
        selected=selected,
        deferred=deferred,
        silenced=silenced,
        approvals=approvals,
        run_id=run_id,
    )
    briefing_path = out_dir / "briefing.md"
    briefing_path.write_text(briefing, encoding="utf-8")

    trace.record(
        event_id="-",
        gate="run",
        decided="finish",
        reason=(
            f"이벤트 {len(events)}건 → 후보 {len(candidates)}건 → 카드 {len(selected)}건, "
            f"보류 {len(deferred)}건, 침묵 {len(silenced)}건, 승인 처리 {len(approvals)}건"
        ),
    )

    decision = build_decision(
        run_id=run_id,
        store=store,
        profile=profile,
        now=now,
        briefing_time=briefing_time,
        shift=shift,
        items=items,
        deferred=deferred,
        silenced=silenced,
        approvals=approvals,
        trace_counts={"total": trace.count},
        judge_mode=judge_mode,
        model=cfg.model or (None if judge_mode != "llm" else __import__("os").environ.get("SHIFT_BRIEF_MODEL", "gemini-3.5-flash")),
    )
    decision_path = out_dir / "decision.json"
    decision_path.write_text(json.dumps(decision, ensure_ascii=False, indent=2), encoding="utf-8")

    trace.close()
    return RunResult(
        run_id=run_id,
        out_dir=out_dir,
        briefing_path=briefing_path,
        decision_path=decision_path,
        trace_path=Path(cfg.traces_dir) / f"{run_id}.jsonl",
        summary=decision["summary"],
    )


# --------------------------------------------------------------------------- CLI
def _parse_now(value: str | None) -> datetime:
    if not value:
        return DEFAULT_NOW
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        from zoneinfo import ZoneInfo

        dt = dt.replace(tzinfo=ZoneInfo("Asia/Seoul"))
    return dt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="출근 전 3분 — 매장 오픈 판단 비서 (이벤트 재생)")
    parser.add_argument("--events", default="data/events/2026-12-11")
    parser.add_argument("--profile", default="data/profiles/profile-a.yaml")
    parser.add_argument("--store-dir", default="data/store")
    parser.add_argument("--out", default="outputs")
    parser.add_argument("--traces", default="traces")
    parser.add_argument("--now", default=None, help="기준 시각(ISO). 기본 2026-12-11T08:30:00+09:00")
    parser.add_argument("--judge", default="auto", choices=["auto", "llm", "rule"])
    parser.add_argument("--approval", default="approve", choices=["approve", "reject", "ask"])
    parser.add_argument("--reject-reason", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--plan-tool", action="store_true", help="TodoListMiddleware(계획 도구) 사용")
    parser.add_argument("--no-draft", action="store_true", help="초안·승인 단계 생략")
    parser.add_argument("--print-prompts", action="store_true", help="판단 프롬프트를 출력(검증·시연용)")
    args = parser.parse_args(argv)

    cfg = RunConfig(
        events=args.events,
        profile=args.profile,
        store_dir=args.store_dir,
        out_root=args.out,
        traces_dir=args.traces,
        now=_parse_now(args.now),
        judge=args.judge,
        approval=args.approval,
        reject_reason=args.reject_reason,
        model=args.model,
        run_id=args.run_id,
        plan_tool=args.plan_tool,
        draft=not args.no_draft,
        print_prompts=args.print_prompts,
    )
    result = run(cfg)
    print(f"run_id: {result.run_id}")
    print(f"브리핑: {result.briefing_path}")
    print(f"판단:   {result.decision_path}")
    print(f"trace:  {result.trace_path}")
    print(f"요약:   {json.dumps(result.summary, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
