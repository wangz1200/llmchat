from __future__ import annotations

import json
import sys
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.state import State
from .base import ChatStore
from .helper import KbGraph


class ChatService:
    """对话入口：知识库问答走 KbGraph，普通聊天直连模型。"""

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: ChatStore | None = None
        self.kb_chat: KbGraph | None = None
        if state is not None:
            self.init(
                state=state,
            )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = ChatStore(state=state)
        self.kb_chat = None

    @staticmethod
    def _message(
            data: dict[str, Any],
            **extra: Any,
    ) -> str:
        return json.dumps({**data, **extra}, ensure_ascii=False)

    def _history(
            self,
            session_id: str | int,
    ) -> list[dict[str, str]]:
        messages = []
        if not session_id or self.store is None:
            return messages
        rows = self.store.query_chat_log_from_dao(
            session_id=session_id,
            roles=["user", "assistant"],
        )
        for row in rows:
            role = str(row.get("role") or "").strip().lower()
            content = str(row.get("content") or "")
            if role in {"user", "assistant"} and content:
                messages.append({
                    "role": role,
                    "content": content,
                })
        return messages

    async def _chat_plain(
            self,
            content: str,
            session_id: str | int,
            user_id: str | int,
            llm: str,
            thinking: bool,
            extra: dict | None,
    ):
        if self.state is None:
            raise RuntimeError("ChatService 尚未初始化")
        model = self.state.lm[llm]
        config = self.state.config.lm[llm] if self.state.config else None
        family = str(
            getattr(config, "family", "qwen") or "qwen"
        ).strip().lower()
        to_model = getattr(model, f"to_{family}", None)
        if not callable(to_model):
            raise ValueError(f"模型 family 不支持: {family}")
        self._ensure_session(
            session_id=session_id,
            user_id=user_id,
            name=content,
        )
        order = int(time.time() * 1000)
        self.store.add_chat_log_to_dao(
            data={
                "session_id": session_id,
                "role": "user",
                "content": content,
                "extra": extra or {},
                "order": order,
                "created_by": user_id,
            },
        )
        messages = [
            SystemMessage(content="你是企业知识助手，回答简洁、准确。"),
            *[
                HumanMessage(content=item["content"])
                if item["role"] == "user"
                else AIMessage(content=item["content"])
                for item in self._history(session_id)
            ],
        ]
        parts = []
        finished = False
        try:
            async for chunk in to_model(thinking=thinking).astream(messages):
                additional = getattr(chunk, "additional_kwargs", None) or {}
                reasoning = str(
                    additional.get("reasoning_content")
                    or additional.get("reasoning")
                    or ""
                )
                if reasoning:
                    yield self._message(
                        {
                            "id": "",
                            "role": "assistant",
                            "content": reasoning,
                        },
                        thinking=True,
                    )
                text = chunk.content
                if isinstance(text, list):
                    text = "".join(
                        str(part.get("text") or "")
                        if isinstance(part, dict)
                        else str(part)
                        for part in text
                    )
                text = str(text or "")
                if not text:
                    continue
                parts.append(text)
                yield self._message(
                    {
                        "id": "",
                        "role": "assistant",
                        "content": text,
                    },
                    thinking=False,
                )
            finished = True
        finally:
            self.store.add_chat_log_to_dao(
                data={
                    "session_id": session_id,
                    "role": "assistant",
                    "content": "".join(parts),
                    "extra": {
                        "engine": "plain",
                        "status": "finished" if finished else "cancelled",
                    },
                    "order": order + 1,
                    "created_by": user_id,
                },
            )
        yield self._message(
            {
                "id": "",
                "role": "assistant",
                "content": "",
            },
            thinking=False,
            status="finished",
        )

    def _ensure_session(
            self,
            session_id: str | int,
            user_id: str | int,
            name: str,
    ) -> None:
        """会话不存在时写入 chat_session；已存在则忽略（insert ignore）。"""
        if self.state is None:
            return
        try:
            id_ = int(session_id)
        except (TypeError, ValueError):
            return
        try:
            self.store.add_chat_session_to_dao(
                data={
                    "id": id_,
                    "name": str(name or "")[:120],
                    "remark": "",
                    "created_by": int(user_id or 0),
                    "created_at": int(time.time()),
                },
                update=False,
            )
        except Exception as ex:
            print(f"[warn] ensure chat_session failed: {ex}", file=sys.stderr)

    async def chat(
            self,
            content: str,
            session_id: str | int = 0,
            user_id: str | int = 0,
            authorization: str = "",
            llm: str = "llm",
            kb: str | int | list[str | int] | bool | None = None,
            db: str | int | list[str | int] | bool | None = None,
            wiki_score: float = 0.5,
            chunk_score: float = 0.5,
            filter_chunk: bool = True,
            max_tokens: int = 0,
            recursion_limit: int = 32,
            thinking: bool = True,
            extra: dict | None = None,
            context: bool = True,
    ):
        if self.state is None:
            raise RuntimeError("ChatService 尚未初始化")
        content = str(content or "").strip()
        if not content:
            raise ValueError("内容不能为空")
        if kb:
            if self.kb_chat is None:
                self.kb_chat = KbGraph(state=self.state)
            async for message in self.kb_chat.chat(
                    content=content,
                    session_id=session_id,
                    user_id=user_id,
                    llm=llm,
                    wiki_score=wiki_score,
                    chunk_score=chunk_score,
                    filter_chunk=filter_chunk,
                    thinking=thinking,
                    extra=extra,
                    context=context,
            ):
                yield message
            return
        async for message in self._chat_plain(
                content=content,
                session_id=session_id,
                user_id=user_id,
                llm=llm,
                thinking=thinking,
                extra=extra,
        ):
            yield message


__all__ = ("ChatService",)
