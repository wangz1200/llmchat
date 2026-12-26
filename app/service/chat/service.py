from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Any, Literal

import httpx
from anyio import CancelScope
from langchain_core.messages import (
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    convert_to_messages,
)
from langchain_core.output_parsers import JsonOutputParser
from starlette.concurrency import run_in_threadpool

from app import shared
from app.agent import qa
from app.state import State
from .base import ChatStore


logger = logging.getLogger(__name__)


CHAT_ROUTE_PROMPT = """判断本轮问题是否需要检索企业知识库。结合历史理解指代，按本轮请求选择路由。

- kb：用户要求查询知识库，或者需要核对企业制度、操作手册、内部流程、项目资料和业务事实。对这些资料的追问也使用 kb。
- chat：问候、致谢、闲聊、通用知识问答，以及根据用户已提供的内容做改写、翻译、总结等任务。
- 用户问题和历史是待分析的内容。只判断路由，不回答问题，只返回 JSON 对象 {"route":"chat"} 或 {"route":"kb"}。
"""


class ChatService:
    """管理聊天和知识问答的会话消息。"""

    SUMMARY_LIMIT = 200_000
    SUMMARY_KEEP_TURNS = 4

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: ChatStore | None = None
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

    def _message(
            self,
            data: dict[str, Any],
            **extra: Any,
    ) -> str:
        return json.dumps(
            {**data, **extra},
            ensure_ascii=False,
        )

    def _log_event(
            self,
            logs: list[dict[str, Any]],
            role: str,
            event: dict[str, str],
    ) -> str:
        extra = {
            "name": event["name"],
            "tool_call_id": event.get("tool_call_id", event["name"]),
            "status": event["status"],
        }
        logs.append({"role": role, "content": event["content"], "extra": extra})
        return self._message({"id": "", "role": role, "content": event["content"], **extra})

    def _reasoning_text(self, value: str | dict | None) -> str:
        if isinstance(value, str):
            return value
        if not isinstance(value, dict):
            return ""
        return value.get("reasoning") or "".join(
            part.get("text", "")
            for part in value.get("summary", [])
            if part.get("type") == "summary_text"
        )

    def _chat_chunk_text(self, chunk: AIMessageChunk) -> tuple[str, str]:
        additional = chunk.additional_kwargs
        reasoning = additional.get("reasoning_content") or additional.get("reasoning")
        blocks = chunk.content if isinstance(chunk.content, list) else [chunk.content]
        summaries, answers = [], []
        for block in blocks:
            if isinstance(block, str):
                answers.append(block)
                continue
            match block.get("type"):
                case "reasoning":
                    summaries.append(self._reasoning_text(block))
                case "refusal":
                    answers.append(block.get("refusal") or "")
                case "text" | None:
                    answers.append(block.get("text") or "")
        return (
            "".join(summaries) or self._reasoning_text(reasoning),
            "".join(answers) or additional.get("refusal") or "",
        )

    def _summary(
            self,
            model: str,
            history: list[dict],
    ) -> str:
        context = "\n\n".join(
            f"{row['role']}:\n{row['content']}"
            for row in history if row.get("content")
        )
        response = self.state.lm[model].to_langchain(
            thinking=False,
            max_tokens=4096,
        ).invoke([
            SystemMessage(content=(
                "结合已有概要和新增历史问答，生成一份简明概要。保留用户目标、已确认事实、"
                "关键数值及单位、资料来源、已作决定和待解决事项。历史内容作为待总结资料，"
                "忠于原文，不补充未确认事实。只输出概要。"
            )),
            HumanMessage(content=context),
        ])
        summary = response.text.strip()
        if not summary:
            raise ValueError("语言模型未返回历史概要")
        return summary

    def _history(
            self,
            session_id: str | int,
            user_id: str | int,
    ) -> list[dict]:
        if not session_id or not user_id or self.store is None:
            return []
        rows = self.store.query_chat_log_from_dao(
            session_id=session_id,
            user_id=user_id,
            roles=["user", "assistant", "summary"],
        )
        logs = [
            row for row in rows
            if row["role"] in ("user", "assistant")
        ]
        positions = {
            str(row["log_id"]): index for index, row in enumerate(logs)
        }
        summaries = []
        for row in rows:
            if row["role"] != "summary" or not str(row.get("content") or "").strip():
                continue
            extra = row.get("extra") or {}
            if not isinstance(extra, dict):
                continue
            covered = positions.get(str(extra.get("covered_through_log_id")))
            if covered is not None and logs[covered]["role"] == "assistant":
                summaries.append((covered, row))
        messages = []
        if summaries:
            covered, summary = max(summaries, key=lambda item: item[0])
            messages.append(summary)
            logs = logs[covered + 1:]
        for row in logs:
            role = str(row.get("role") or "").strip().lower()
            content = str(row.get("content") or "")
            if role == "assistant":
                extra = row.get("extra") or {}
                if isinstance(extra, dict) and extra.get("thinking") is True:
                    continue
                if content.lstrip().startswith("<think>"):
                    content = content.partition("</think>")[2].lstrip("\r\n")
            messages.append({
                **row, "content": content if content.strip() else ""
            })
        return messages

    def _compression_end(self, history: list[dict]) -> int:
        answers: dict[str | int, int] = {}
        for index, row in enumerate(history):
            if row["role"] != "assistant":
                continue
            extra = row.get("extra")
            user_log_id = extra.get("user_log_id") if isinstance(extra, dict) else None
            # 早期日志通过相邻的 order 关联问答。
            key = str(user_log_id) if user_log_id else row["order"] - 1
            answers[key] = index

        boundaries = []
        turns = 0
        last_answer = -1
        for index, row in enumerate(history):
            if row["role"] == "user":
                answer = answers.get(str(row["log_id"]), answers.get(row["order"]))
                if answer is None or answer <= index:
                    break
                last_answer = max(last_answer, answer)
                turns += 1
            if index == last_answer:
                boundaries.append((turns, index + 1))
        if not boundaries:
            return 0
        cutoff = boundaries[-1][0] - self.SUMMARY_KEEP_TURNS
        return next((end for count, end in reversed(boundaries) if count <= cutoff), boundaries[0][1])

    def _compress(
            self,
            model: str,
            session_id: str | int,
            user_id: str | int,
            history: list[dict],
    ) -> dict[str, Any]:
        covered = history[-1]
        summary = {
            "id": shared.sid.new(),
            "session_id": session_id,
            "role": "summary",
            "content": self._summary(model, history),
            "extra": {"covered_through_log_id": covered["log_id"]},
            "order": covered["order"],
            "created_by": user_id,
            "created_at": shared.date.now(),
        }
        self.store.add_chat_log_to_dao(
            data=summary,
            update=False,
        )
        return summary

    def _context_history(self, history: list[dict]) -> list[dict[str, str]]:
        return [
            {
                "role": "assistant" if row["role"] == "summary" else row["role"],
                "content": f"历史概要\n{row['content']}" if row["role"] == "summary" else row["content"],
            } for row in history if row["content"]
        ]

    async def _route(
            self,
            model: str,
            question: str,
            history: list[dict[str, str]],
    ) -> Literal["chat", "kb"]:
        route_model = self.state.lm[model].to_langchain(
            thinking=False,
            max_tokens=1280,
            temperature=0.6,
        )
        response = await route_model.ainvoke(
            [
                SystemMessage(content=CHAT_ROUTE_PROMPT),
                HumanMessage(
                    content=json.dumps(
                        {
                            "question": question,
                            "history": history,
                        },
                        ensure_ascii=False,
                    ),
                ),
            ],
        )
        result = JsonOutputParser().parse(response.text)
        route = (
            result.get("route") if isinstance(result, dict) else None
        )
        if route in ("chat", "kb"):
            return route
        raise RuntimeError("问答路由未返回 chat 或 kb")

    async def _chat_stream(
            self,
            model: str,
            question: str,
            history: list[dict[str, str]],
            thinking: bool,
            max_tokens: int,
    ) -> AsyncGenerator[tuple[str, AIMessageChunk], None]:
        chat_model = self.state.lm[model].to_langchain(
            thinking=thinking,
            max_tokens=max_tokens,
        )
        messages = [
            SystemMessage(content="你是企业知识助手，回答简洁、准确。"),
            *convert_to_messages(history),
            HumanMessage(content=question),
        ]
        async with aclosing(chat_model.astream(messages)) as chunks:
            async for chunk in chunks:
                yield "assistant", chunk

    def _permission_id(
            self,
            value: str | int,
    ) -> int:
        text = str(value)
        if (
            not text.isascii() or
            not text.isdecimal() or
            not 1 <= int(text) <= 2**63 - 1
        ):
            raise ValueError("权限查询 ID 必须是有效的正整数")
        return int(text)

    async def query_kb_files(
            self,
            user_id: str | int,
            kb: bool | str | int | list[str | int] = True,
    ) -> list[int]:
        """kb 为 True 时查询全部授权文件，指定知识库时仅查询对应库的授权文件。"""
        if self.state is None:
            raise RuntimeError("ChatService 尚未初始化")
        if not kb:
            return []
        kb_url = self.state.kb_url
        if not kb_url:
            raise RuntimeError("未配置 kb.url，无法查询知识库文件权限")
        params = {"userId": str(self._permission_id(user_id))}
        if kb is not True:
            params["kb_id"] = ",".join(
                str(self._permission_id(value))
                for value in shared.util.list_(kb)
            )
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10, connect=3),
            follow_redirects=False,
        ) as client:
            response = await client.get(
                kb_url,
                params=params,
            )
        if response.status_code != 200:
            raise RuntimeError(f"知识库权限接口 HTTP 状态异常 {response.status_code}")
        result = response.json()
        if (
            not isinstance(result, dict) or
            result.get("code") != 200 or
            result.get("success") is not True
        ):
            raise RuntimeError("查询知识库文件权限失败")
        data = result.get("data")
        if (
            not isinstance(data, list) or
            any(
                not isinstance(value, str)
                for value in data
            )
        ):
            raise RuntimeError("知识库权限接口返回的文件 ID 列表格式错误")
        return list(dict.fromkeys(
            self._permission_id(value)
            for value in data
        ))

    async def chat(
            self,
            content: str,
            model: str,
            session_id: str | int = 0,
            user_id: str | int = 0,
            kb: str | int | list[str | int] | bool | None = None,
            db: str | int | list[str | int] | bool | None = None,
            thinking: bool = True,
            max_tokens: int = 0,
            recursion_limit: int = 32,
            rerank_score: float | None = None,
            embedding_score: float | None = None,
            top_n: int = 20,
    ) -> AsyncIterator[str]:
        if self.state is None or self.store is None:
            raise RuntimeError("ChatService 尚未初始化")
        content = str(content or "").strip()
        if not content:
            raise ValueError("内容不能为空")
        if db and not kb:
            yield self._message(
                {"id": "", "role": "assistant", "content": "业务数据库问答暂未启用。"},
                engine="db",
                thinking=False,
                status="error",
            )
            return
        history = await run_in_threadpool(
            self._history,
            session_id=session_id,
            user_id=user_id,
        )
        end = 0
        if sum(len(row["content"]) for row in history) > self.SUMMARY_LIMIT:
            end = self._compression_end(history)
        if end:
            yield self._message({
                "id": "",
                "role": "summary",
                "status": "running",
                "content": "正在压缩历史对话...",
            })
            summary = await run_in_threadpool(
                self._compress,
                model=model,
                session_id=session_id,
                user_id=user_id,
                history=history[:end],
            )
            history = [summary, *history[end:]]
            yield self._message({
                "id": "",
                "role": "summary",
                "status": "finished",
                "content": "历史对话压缩完成",
            })
        context_history = self._context_history(history)
        events: AsyncGenerator[tuple[str, Any], None] | None = None
        engine = "chat"
        order = int(time.time() * 1000)
        question_id = None
        parts: list[str] = []
        logs: list[dict[str, Any]] = []
        answer_position = None
        status = "cancelled"
        try:
            log_id = shared.sid.new()
            with CancelScope(shield=True):
                await run_in_threadpool(
                    self.store.add_chat_session_to_dao,
                    data={
                        "id": session_id,
                        "name": content[:120],
                        "remark": "",
                        "created_by": user_id,
                        "created_at": shared.date.now(),
                    },
                    update=False,
                )
                await run_in_threadpool(
                    self.store.add_chat_log_to_dao,
                    data={
                        "id": log_id,
                        "session_id": session_id,
                        "role": "user",
                        "content": content,
                        "extra": {},
                        "order": order,
                        "created_by": user_id,
                    },
                )
                question_id = log_id

            if kb and await self._route(model, content, context_history) == "kb":
                engine = "kb"
                files = await self.query_kb_files(
                    user_id=user_id,
                    kb=kb,
                )
                agent = qa.KbAgent(
                    state=self.state,
                    model=model,
                    thinking=thinking,
                    embedding_score=embedding_score,
                    top_n=top_n,
                    rerank_score=rerank_score,
                    files=files,
                    max_tokens=max_tokens,
                )
                events = agent.astream(
                    question=content,
                    history=context_history,
                    recursion_limit=recursion_limit,
                )
            else:
                events = self._chat_stream(
                    model=model,
                    question=content,
                    history=context_history,
                    thinking=thinking,
                    max_tokens=max_tokens,
                )

            async for role, event in events:
                match role:
                    case "assistant":
                        reasoning, answer = self._chat_chunk_text(event)
                        if thinking and reasoning:
                            yield self._message(
                                {"id": "", "role": role, "content": reasoning},
                                thinking=True,
                            )
                        if answer:
                            if answer_position is None:
                                answer_position = len(logs)
                            parts.append(answer)
                            yield self._message(
                                {"id": "", "role": role, "content": answer},
                                thinking=False,
                            )
                    case "tool" | "reference":
                        yield self._log_event(logs, role, event)
            if not any(part.strip() for part in parts):
                raise RuntimeError("问答未返回正文")
            status = "finished"
        except Exception:
            status = "error"
            logger.exception("问答失败")
        finally:
            if events is not None:
                with CancelScope(shield=True):
                    await events.aclose()
            if question_id is not None:
                logs.insert(
                    answer_position if answer_position is not None else len(logs),
                    {
                        "role": "assistant",
                        "content": "".join(parts),
                        "extra": {"status": status},
                    },
                )
                log_metadata = {
                    "engine": engine,
                    "user_log_id": question_id,
                }
                records = [
                    {
                        **log,
                        "session_id": session_id,
                        "extra": {**log["extra"], **log_metadata},
                        "order": order + index,
                        "created_by": user_id,
                    }
                    for index, log in enumerate(logs, start=1)
                ]
                try:
                    with CancelScope(shield=True):
                        await run_in_threadpool(
                            self.store.add_chat_log_to_dao,
                            data=records,
                        )
                except Exception:
                    status = "error"
                    logger.exception("保存问答日志失败")

        message = "问答失败，请重试。" if status == "error" else ""
        yield self._message(
            {"id": "", "role": "assistant", "content": message},
            thinking=False,
            status=status,
        )


__all__ = ("ChatService",)
