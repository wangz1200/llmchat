from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import sqlalchemy as sa

from app.agent.file import SyncFileAgent
from app.service.file.base import AddFileChunkToDao, AddFileChunkToVector, QueryFileChunkFromDao, QueryFileChunkListFromDao
from app.store import FileChunkTable


class FileChunkMetadataTests(TestCase):

    def setUp(self) -> None:
        self.engine = sa.create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        metadata = sa.MetaData()
        self.table = sa.Table(FileChunkTable.TABLE_NAME, metadata, *FileChunkTable.columns())
        metadata.create_all(self.engine)
        dao = SimpleNamespace(
            client=self.engine,
            table=SimpleNamespace(get=lambda name: metadata.tables[name]),
            select=sa.select,
            insert=lambda table, update=None: sa.insert(table),
            begin=lambda tx=None: nullcontext(tx) if tx is not None else self.engine.begin(),
            list_=lambda rows: [dict(row._mapping) for row in rows],
        )
        self.state = SimpleNamespace(
            dao=dao,
            embedder=SimpleNamespace(embed=Mock(return_value={"data": [{"embedding": [0.1, 0.2]}]})),
            vector=SimpleNamespace(upsert=Mock()),
        )

    def chunk(self, id_=11, pid=10) -> dict:
        return {
            "id": id_, "pid": pid, "file_id": 42, "type": "file.text", "keyword": "维修审批",
            "text": "维修前应提交审批。",
        }

    def test_chunks_round_trip_through_query_and_paginated_list(self) -> None:
        parent = self.chunk(10, 0)
        child = self.chunk()
        AddFileChunkToDao(self.state)([parent, child])
        rows = QueryFileChunkFromDao(self.state)(file_id=42)
        self.assertEqual({row["chunk_id"] for row in rows}, {10, 11})
        for row in rows:
            self.assertEqual(
                set(row),
                {"chunk_id", "chunk_pid", "chunk_type", "file_id", "keyword", "text", "user_id", "datetime"},
            )
            self.assertEqual(row["text"], child["text"])
        parents = QueryFileChunkFromDao(self.state)(file_id=42, parent=True)
        self.assertEqual([row["chunk_id"] for row in parents], [10])
        total, page = QueryFileChunkListFromDao(self.state)(file_id=42, page_size=1)
        self.assertEqual(total, 2)
        self.assertEqual(page, [row for row in rows if row["chunk_id"] == 11])

    def test_vector_uses_embedding_text_without_forwarding_metadata_to_milvus(self) -> None:
        chunk = {
            **self.chunk(),
            "embedding_text": "主题：维修审批\n车辆管理\n维修前应提交审批。",
            "headings": ["车辆管理", "维修费用"],
        }
        original = deepcopy(chunk)
        AddFileChunkToVector(self.state)(chunk, vector="kb")
        self.state.embedder.embed.assert_called_once_with(text=chunk["embedding_text"])
        payload = self.state.vector.upsert.call_args.kwargs
        self.assertEqual(payload["collection"], "kb")
        self.assertEqual(payload["data"], [{
            "id": 11, "pid": 10, "file_id": 42, "type": "file.text", "text": chunk["embedding_text"], "embedding": [0.1, 0.2],
        }])
        self.assertEqual(chunk, original)

    def test_vector_keeps_plain_text_supported(self) -> None:
        chunk = {"id": 1, "pid": 0, "file_id": 42, "type": "file.text", "text": "已有正文"}
        AddFileChunkToVector(self.state)(chunk, vector="kb")
        self.state.embedder.embed.assert_called_once_with(text="已有正文")

    def test_sync_vector_preserves_enriched_text_and_existing_media_description(self) -> None:
        agent = SyncFileAgent.__new__(SyncFileAgent)
        agent.state = self.state
        agent.store = Mock()
        agent.store.query_file_chunk_from_dao.return_value = [
            {"chunk_id": 11, "chunk_pid": 10, "file_id": 42, "chunk_type": "file.text", "keyword": "维修", "text": "原正文", "embedding_text": "主题：维修\n车辆管理\n原正文"},
            {"chunk_id": 12, "chunk_pid": 0, "file_id": 42, "chunk_type": "file.image", "keyword": "维修流程图", "text": "media/000001.png", "embedding_text": ""},
        ]
        agent.store.query_file_from_dao.return_value = []
        agent.sync_vector(file_id=42, vector="kb")
        data = agent.store.add_file_chunk_to_vector.call_args.kwargs["data"]
        self.assertEqual(data[0]["text"], "主题：维修\n车辆管理\n原正文")
        self.assertEqual(data[1]["text"], "维修流程图")
