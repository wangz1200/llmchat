from __future__ import annotations

import asyncio
import unittest
from types import MethodType, SimpleNamespace

import sqlalchemy as sa

from kb_graph import KbGraph
from app.store import FileChunkTable, FileTable


class FakeDAO:
    def __init__(self):
        self.engine = sa.create_engine("sqlite+pysqlite:///:memory:")
        metadata = sa.MetaData()
        self.file = sa.Table(
            FileTable.TABLE_NAME,
            metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.String),
            sa.Column("type", sa.String),
            sa.Column("created_at", sa.Integer),
        )
        self.file_chunk = sa.Table(
            FileChunkTable.TABLE_NAME,
            metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("file_id", sa.Integer),
            sa.Column("type", sa.String),
            sa.Column("text", sa.String),
        )
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(self.file.insert(), [
                {"id": 1, "name": "a.pdf", "type": "kb", "created_at": 1},
                {"id": 2, "name": "b.xlsx", "type": "kb", "created_at": 2},
                {"id": 3, "name": "chat.docx", "type": "chat", "created_at": 3},
            ])
        tables = {"file": self.file, "file_chunk": self.file_chunk}
        self.table = SimpleNamespace(get=tables.get)

    @staticmethod
    def select(*columns):
        return sa.select(*columns)

    def begin(self):
        return self.engine.begin()

    @staticmethod
    def list_(rows):
        return rows.mappings().all()


class KbGraphCopyTest(unittest.IsolatedAsyncioTestCase):
    async def test_independent_copy_builds_and_runs_context_pages_answer(self):
        # Bypass KbGraph.__init__: graph nodes are replaced with deterministic test nodes,
        # so this checks graph wiring without connecting to DAO, vector DB, or LLM APIs.
        kb = KbGraph.__new__(KbGraph)
        kb.state = SimpleNamespace()

        async def context(self, state, model="default"):
            return {"query": state["question"], "keywords": ["sample"]}

        async def route(self, state, model="default"):
            return {"route": "knowledge", "data_operation": "none"}

        async def pages(
                self,
                state,
                vector,
                wiki_score=0.3,
                chunk_score=0.4,
        ):
            return {
                "material_text": "<files><file name=\"sample\"><chunk>evidence</chunk></file></files>",
                "material_files": ["sample"],
                "references": [{"file_id": "1", "name": "sample"}],
            }

        async def review_pages(self, state, model="default"):
            return {"evidence_found": True, "continue_search": False}

        async def answer(self, state, model="default", thinking=False):
            return {"answer": f"answered:{state['question']}"}

        kb._context = MethodType(context, kb)
        kb._route = MethodType(route, kb)
        kb._pages = MethodType(pages, kb)
        kb._review_pages = MethodType(review_pages, kb)
        kb._answer = MethodType(answer, kb)
        graph = kb._build_graph(
            model="test", vector="kb", wiki_score=0.3, chunk_score=0.4,
        )

        events = []
        async for event in graph.astream(
            {
                "question": "test question", "history": [],
                "search_round": 0, "max_search_rounds": 3,
                "attempted_queries": [],
            },
            stream_mode="updates",
        ):
            events.extend(event.keys())

        self.assertEqual(
            events,
            ["route", "context", "pages", "review_pages", "answer"],
        )

    async def test_empty_knowledge_result_reanalyzes_and_retries(self):
        kb = KbGraph.__new__(KbGraph)
        kb.state = SimpleNamespace()
        calls = {"pages": 0}

        async def route(self, state, model="default"):
            return {"route": "knowledge", "data_operation": "none"}

        async def context(self, state, model="default"):
            return {"query": state["question"], "keywords": ["原关键词"]}

        async def pages(self, state, vector, wiki_score=0.3, chunk_score=0.4):
            calls["pages"] += 1
            material = "" if calls["pages"] == 1 else "<files><file>相关原文</file></files>"
            return {
                "search_round": int(state.get("search_round") or 0) + 1,
                "attempted_queries": [
                    *(state.get("attempted_queries") or []),
                    str(state.get("query") or state["question"]),
                ],
                "material_text": material,
                "material_files": [] if not material else ["相关文件"],
                "references": [],
            }

        async def review_pages(self, state, model="default"):
            if state["search_round"] == 1:
                return {
                    "evidence_found": False,
                    "continue_search": True,
                    "search_feedback": "首轮没有命中相关内容",
                    "next_query": "扩展后的独立检索问题",
                    "material_text": "",
                    "material_files": [],
                    "references": [],
                }
            return {"evidence_found": True, "continue_search": False}

        async def retry_query(self, state, model="default"):
            return {"query": "扩展后的独立检索问题", "keywords": ["扩展关键词"]}

        async def answer(self, state, model="default", thinking=False):
            return {"answer": "基于第二轮证据回答"}

        kb._route = MethodType(route, kb)
        kb._context = MethodType(context, kb)
        kb._pages = MethodType(pages, kb)
        kb._review_pages = MethodType(review_pages, kb)
        kb._retry_query = MethodType(retry_query, kb)
        kb._answer = MethodType(answer, kb)
        graph = kb._build_graph(
            model="test", vector="kb", wiki_score=0.3, chunk_score=0.4,
        )

        events = []
        async for event in graph.astream(
            {
                "question": "test question", "history": [],
                "search_round": 0, "max_search_rounds": 3,
                "attempted_queries": [],
            },
            stream_mode="updates",
        ):
            events.extend(event.keys())

        self.assertEqual(calls["pages"], 2, events)
        self.assertEqual(events.count("pages"), 2, events)
        self.assertEqual(events.count("review_pages"), 2, events)
        self.assertEqual(events[events.index("retry_query") + 1], "pages")

    async def test_document_count_question_uses_data_branch_without_wiki_search(self):
        kb = KbGraph.__new__(KbGraph)
        kb.state = SimpleNamespace()

        async def route(self, state, model="default"):
            return {"route": "data", "data_operation": "document_count"}

        async def data_query(self, state, model="default"):
            return {"data_result": {"rows": [{"count": 42}]}}

        async def data_answer(self, state, model="default"):
            return {"answer": f"知识库中共有 {state['data_result']['rows'][0]['count']} 篇文档。"}

        async def unexpected(self, *args, **kwargs):
            raise AssertionError("data branch must not call knowledge retrieval")

        kb._route = MethodType(route, kb)
        kb._data_query = MethodType(data_query, kb)
        kb._data_answer = MethodType(data_answer, kb)
        kb._context = MethodType(unexpected, kb)
        kb._pages = MethodType(unexpected, kb)
        kb._answer = MethodType(unexpected, kb)
        graph = kb._build_graph(
            model="test", vector="kb", wiki_score=0.3, chunk_score=0.4,
        )

        events = []
        async for event in graph.astream(
            {"question": "知识库里一共有多少篇文档？", "history": []},
            stream_mode="updates",
        ):
            events.extend(event.keys())

        self.assertEqual(events, ["route", "data_query", "data_answer"])

    async def test_sql_query_uses_schema_and_returns_read_only_rows(self):
        kb = KbGraph.__new__(KbGraph)
        kb.state = SimpleNamespace(dao=FakeDAO())
        kb._llm_json = lambda system, user, model: {
            "sql": "SELECT COUNT(*) AS count FROM file WHERE type = 'kb'"
        }

        result = await kb._data_query(
            {"question": "知识库里一共有多少篇文档？"}, model="test"
        )

        self.assertEqual(result["data_result"]["rows"], [{"count": 2}])
        self.assertIn("file_chunk", kb._data_schema())
        self.assertEqual(
            kb._validate_data_sql("SELECT name FROM file WHERE type = 'kb'"),
            "SELECT name FROM file WHERE type = 'kb'",
        )
        with self.assertRaises(ValueError):
            kb._validate_data_sql("DELETE FROM file")
        with self.assertRaises(ValueError):
            kb._validate_data_sql("SELECT * FROM task")
        with self.assertRaises(ValueError):
            kb._validate_data_sql("SELECT COUNT(*) FROM file")


if __name__ == "__main__":
    unittest.main()
