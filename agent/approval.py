"""관문 5 — 승인.

`draft_post` 는 `interrupt_on` 으로 막혀 있어, 승인 전에는 파일이 생기지 않습니다.
정책 객체는 승인/거절만 결정하며, 거절 사유는 trace 와 decision.json 에 남습니다.
"""

from __future__ import annotations

from typing import Callable, Literal

DecisionValue = Literal["approve", "reject"]


class ApprovalPolicy:
    def decide(self, request: dict) -> tuple[DecisionValue, str | None]:  # pragma: no cover
        raise NotImplementedError


class AutoApprove(ApprovalPolicy):
    """데모·검증용: 승인."""

    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason

    def decide(self, request: dict) -> tuple[DecisionValue, str | None]:
        return "approve", self.reason


class AutoReject(ApprovalPolicy):
    """데모·검증용: 거절. 사유가 그대로 기록됩니다."""

    def __init__(self, reason: str = "사용자가 게시를 거절함") -> None:
        self.reason = reason

    def decide(self, request: dict) -> tuple[DecisionValue, str | None]:
        return "reject", self.reason


class ScriptedApproval(ApprovalPolicy):
    """테스트용: 미리 정한 결정을 순서대로 돌려줍니다."""

    def __init__(self, decisions: list[tuple[DecisionValue, str | None]]) -> None:
        self.decisions = list(decisions)

    def decide(self, request: dict) -> tuple[DecisionValue, str | None]:
        if not self.decisions:
            return "reject", "더 이상 승인 절차 없음"
        return self.decisions.pop(0)


class CLIApproval(ApprovalPolicy):
    """터미널에서 초안을 보여 주고 y/n 을 묻습니다(데모·영상 촬영용)."""

    def __init__(self, input_fn: Callable[[str], str] = None, output_fn: Callable[[str], None] = print) -> None:
        self.input_fn = input_fn or input
        self.output_fn = output_fn

    def decide(self, request: dict) -> tuple[DecisionValue, str | None]:
        action = (request.get("action_requests") or [{}])[0]
        args = action.get("args") or {}
        self.output_fn("\n--- 승인 요청: 매장 공지 초안 ---")
        self.output_fn(f"채널: {args.get('channel')}")
        self.output_fn(f"제목: {args.get('title')}")
        self.output_fn(f"본문:\n{args.get('body')}")
        answer = (self.input_fn("이 초안을 사용하시겠습니까? (y/n, 사유 입력은 n 사유): ") or "").strip()
        if answer.lower().startswith("y"):
            return "approve", None
        reason = answer[1:].strip() if answer.lower().startswith("n") else ""
        return "reject", reason or "사용자가 게시를 거절함"


def build_policy(name: str, reject_reason: str | None = None) -> ApprovalPolicy:
    key = (name or "approve").lower()
    if key in ("approve", "auto", "auto-approve", "y"):
        return AutoApprove()
    if key in ("reject", "auto-reject", "n"):
        return AutoReject(reject_reason or "사용자가 게시를 거절함")
    if key in ("ask", "cli"):
        return CLIApproval()
    raise ValueError(f"알 수 없는 승인 정책: {name}")
