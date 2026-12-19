from __future__ import annotations

import json
import unittest
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, Mock, patch

import sqlalchemy as sa
from fastapi import Request
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, AIMessageChunk

from app.agent.qa.kb import KbAgent
from app.api import chat
from app.service.chat import ChatService
from app.shared.db.dao import DAO, Table
from app.state import State
from app.store import ChatLogTable, ChatSessionTable, FileChunkTable, FileTable


class _TestDAO(DAO):

    def __init__(self) -> None:
        self.client = sa.create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=sa.pool.StaticPool,
        )
        self.table = Table(self.client, sa.MetaData())
        for schema in (ChatLogTable, ChatSessionTable, FileTable, FileChunkTable):
            self.table.create(schema.TABLE_NAME, schema.columns())

    def insert(
            self,
            table: sa.Table,
            update: bool | None = None,
    ) -> sa.Insert:
        return sa.insert(table)


class KbChatTest(unittest.IsolatedAsyncioTestCase):

    def setUp(self) -> None:
        self.state = State()
        self.state.dao = _TestDAO()
        self.addCleanup(self.state.dao.client.dispose)
        self.state.vector = Mock()
        self.state.embedder = Mock()
        self.state.embedder.embed.return_value = {"data": [{"embedding": [0.5]}]}
        self.state.reranker = Mock(return_value=[{"score": 0.8}])
        self.state.lm["test"] = Mock()
        self.llm = self.state.lm["test"].to_langchain.return_value
        self.llm.ainvoke = AsyncMock(return_value=AIMessage(content='{"route":"kb"}'))
        self.service = ChatService(state=self.state)
        self.service.query_kb_files = AsyncMock(return_value=[101])
        self.enterContext(patch.object(chat, "chat_service", self.service))
        self.request = Request({"type": "http", "session": {"user_id": 7}})

    async def _events(
            self,
            **params,
    ) -> list[dict]:
        request = chat.ChatReq(
            content="那由谁审批？",
            session_id=42,
            model="test",
            **params,
        )
        response = await chat.chat_req(
            self.request,
            request,
        )
        return [
            json.loads(item)
            async for item in response.body_iterator
        ]

    async def test_authorized_follow_up_and_history(self) -> None:
        with self.state.dao.begin() as tx:
            tx.execute(
                self.state.dao.table["file"].insert(),
                [
                    {"id": 101, "name": "工单手册", "md5": "a" * 32},
                    {"id": 102, "name": "其他文件", "md5": "b" * 32},
                ],
            )
            tx.execute(
                self.state.dao.table["file_chunk"].insert(),
                [
                    {"id": 15, "file_id": 101, "type": "file.text", "text": "主管审批"},
                    {"id": 16, "file_id": 101, "type": "file.text", "text": "未引用"},
                    {"id": 17, "file_id": 102, "type": "file.text", "text": "无权限"},
                ],
            )
        self.service.store.add_chat_log_to_dao(
            data={"role": "user", "session_id": 42, "created_by": 7, "content": "怎么提交工单？"},
        )
        self.state.vector.search.return_value = [
            {"id": 17, "pid": 0, "file_id": 102, "distance": 0.99},
            {"id": 18, "pid": 15, "file_id": 101, "distance": 0.95},
            {"id": 16, "pid": 0, "file_id": 101, "distance": 0.91},
        ]
        self.llm.invoke.side_effect = [
            AIMessage(content='{"plan":[{"question":"工单由谁审批？"}]}'),
            AIMessage(content='{"question":"工单的审批人是谁？","keywords":"工单 审批人"}'),
            AIMessage(content='{"answer":"主管审批。","sources":[1]}'),
        ]
        events = await self._events(
            kb=[3],
            score=0,
            max_tokens=1024,
        )
        self.assertEqual(events[-1]["status"], "finished")
        self.service.query_kb_files.assert_awaited_once_with(user_id=7, kb=[3])
        self.assertIn("怎么提交工单", self.llm.invoke.call_args_list[0].args[0][1][1])
        self.assertIn("怎么提交工单", self.llm.invoke.call_args_list[1].args[0][1][1])
        self.assertEqual(
            [
                request.kwargs["text"]
                for request in self.state.embedder.embed.call_args_list
            ],
            ["工单 审批人"],
        )
        params = self.state.vector.search.call_args.kwargs
        self.assertIn("file_id in [101]", params["filter_"])
        self.assertEqual(params["score"], 0)
        self.assertEqual(self.state.reranker.call_count, 2)
        for request in self.state.reranker.call_args_list:
            self.assertEqual(request.kwargs["query"], "工单的审批人是谁？")
        self.assertNotIn("无权限", self.llm.invoke.call_args.args[0][1][1])
        self.assertEqual(self.state.lm["test"].to_langchain.call_args.kwargs["max_tokens"], 1024)
        answer = "".join(
            event["content"]
            for event in events
            if event["role"] == "assistant"
        )
        self.assertEqual(answer, "主管审批。（来源为工单手册）")
        reference = next(
            event
            for event in events
            if event["role"] == "reference"
        )
        refs = json.loads(reference["content"])
        self.assertEqual(refs[0]["file_id"], "101")
        self.assertEqual(refs[0]["chunks"], [{"id": "15", "text": "主管审批"}])
        history = await chat.get_chat_log_req(
            self.request,
            session_id=42,
            log_id=None,
        )
        row = next(
            row
            for row in history.data["list"]
            if row["role"] == "assistant"
        )
        self.assertEqual(row["content"], answer)
        self.assertEqual(row["extra"]["references"], refs)
        tools = row["extra"]["tools"]["calls"]
        self.assertEqual(
            [
                item["name"]
                for item in tools
            ],
            ["search", "review", "answer"],
        )
        self.assertTrue(all(
            item["status"] == "finished"
            for item in tools
        ))

    async def test_exploration_keeps_authorized_files_and_default_score(self) -> None:
        self.state.vector.search.return_value = [
            {"id": 17, "pid": 0, "file_id": 102, "distance": 0.99},
        ]
        self.llm.invoke.side_effect = [
            AIMessage(content='{"plan":[{"question":"那由谁审批？"}]}'),
            AIMessage(content='{"question":"谁是审批人？","keywords":"审批人配置"}'),
            AIMessage(content='{"question":"审核环节由谁负责？","keywords":"审核流程"}'),
            AIMessage(content='{"question":"谁有审批权限？","keywords":"审批权限 角色"}'),
        ]
        events = await self._events()
        self.assertEqual(events[-1]["status"], "finished")
        self.assertEqual(self.state.vector.search.call_count, 3)
        for request in self.state.vector.search.call_args_list:
            self.assertEqual(request.kwargs["score"], 0.7)
            self.assertIn("file_id in [101]", request.kwargs["filter_"])
        self.state.reranker.assert_not_called()
        self.assertNotIn("reference", [
            event["role"]
            for event in events
        ])

    async def test_empty_permissions_skip_knowledge_flow(self) -> None:
        self.service.query_kb_files.return_value = []
        events = await self._events()
        self.assertEqual(events[-1]["status"], "finished")
        self.assertIn("授权", events[0]["content"])
        self.llm.invoke.assert_not_called()
        self.state.embedder.embed.assert_not_called()
        self.state.vector.search.assert_not_called()

    async def test_plain_chat(self) -> None:
        async def respond(
                messages: list,
        ) -> AsyncGenerator[AIMessageChunk, None]:
            yield AIMessageChunk(content="普通回答")
        self.llm.astream = respond
        events = await self._events(kb=False)
        self.assertEqual(events[0]["content"], "普通回答")
        self.assertEqual(events[-1]["status"], "finished")
        self.service.query_kb_files.assert_not_awaited()
        self.llm.ainvoke.assert_not_awaited()

    async def test_sequential_questions_and_thinking(self) -> None:
        plan = [
            {"question": "谁审批"},
            {"question": "他能撤回吗"},
        ]
        model = FakeMessagesListChatModel(responses=[
            AIMessage(content=json.dumps({"plan": plan})),
            AIMessage(content='{"question":"工单由谁审批？","keywords":"工单 审批人"}'),
            AIMessage(content='{"answer":"主管审批","sources":[1]}'),
            AIMessage(content='{"question":"主管能撤回工单吗？","keywords":"主管 工单撤回权限"}'),
            AIMessage(content='{"answer":"可以撤回","sources":[1]}'),
            AIMessage(
                content="主管审批，也可以撤回工单。",
                additional_kwargs={"reasoning_content": "核对手册"},
            ),
        ])
        self.state.lm["test"].to_langchain.return_value = model
        agent = KbAgent(
            state=self.state,
            model="test",
            thinking=True,
            files=[101],
            rerank_score=0,
        )
        agent.rag._search = Mock(return_value=[
            {"file_id": 101, "file_name": "手册", "id": 15, "text": "主管审批，可以撤回"},
        ])
        agent.rag._rerank = Mock(return_value=[{"index": 0, "score": 0.9}])
        events = [
            item
            async for item in agent.astream("谁审批，他能撤回吗")
        ]
        self.assertEqual(
            [
                request.kwargs["text"]
                for request in agent.rag._search.call_args_list
            ],
            ["工单 审批人", "主管 工单撤回权限"],
        )
        self.assertEqual(
            [
                (request.kwargs["query"], request.kwargs["score"])
                for request in agent.rag._rerank.call_args_list
            ],
            [("工单由谁审批？", 0), ("主管能撤回工单吗？", 0)],
        )
        self.assertEqual(
            [
                self.service._chat_chunk_text(chunk)
                for role, chunk in events
                if role == "assistant"
            ],
            [("核对手册", ""), ("", "主管审批，也可以撤回工单。（来源为手册）")],
        )
        self.assertEqual(
            [
                event["tool_call_id"]
                for role, event in events
                if role == "tool" and event["status"] == "finished"
            ],
            ["search-1", "review-1", "search-2", "review-2", "answer-2"],
        )
        references = next(
            json.loads(event["content"])
            for role, event in events
            if role == "reference"
        )
        self.assertEqual(references[0]["chunk_ids"], ["15"])

    async def test_disconnect_during_search(self) -> None:
        self.llm.invoke.return_value = AIMessage(
            content='{"plan":[{"question":"谁审批？"}]}',
        )
        self.state.vector.search.return_value = []
        response = await chat.chat_req(
            self.request,
            chat.ChatReq(content="谁审批？", model="test", session_id=42),
        )
        stream = response.body_iterator
        first = json.loads(await anext(stream))
        self.assertEqual(first["name"], "search")
        await stream.aclose()
        rows = self.service.store.query_chat_log_from_dao(
            session_id=42,
            roles=["assistant"],
        )
        self.assertEqual(rows[0]["extra"]["status"], "cancelled")
