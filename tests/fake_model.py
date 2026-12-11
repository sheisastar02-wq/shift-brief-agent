"""테스트용 스크립트 모델 — LLM 없이 에이전트 그래프·승인 관문을 검증합니다."""

from __future__ import annotations

import json
from typing import Any, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedChatModel(BaseChatModel):
    script: list[AIMessage]
    cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any):  # noqa: D401
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self.script[min(self.cursor, len(self.script) - 1)]
        self.cursor += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])


def draft_call(title: str, body: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "draft_post",
                "args": {
                    "channel": "매장 단톡방",
                    "title": title,
                    "body": body,
                    "related_ids": ["notice-1302"],
                },
                "id": "call-draft-1",
                "type": "tool_call",
            }
        ],
    )


def triage_call(payload: dict[str, Any], tool_name: str = "TriageBatch") -> AIMessage:
    """구조화 출력 도구 호출을 흉내 냅니다(response_format=ToolStrategy)."""
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": tool_name,
                "args": payload,
                "id": "call-triage-1",
                "type": "tool_call",
            }
        ],
    )


def final_text(text: str) -> AIMessage:
    return AIMessage(content=text)
