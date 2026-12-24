from __future__ import annotations

from typing import Literal

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import FileChunkTable, FileTable


class QueryFileFromDao:

    def __init__(
            self,
            state: State,
            name_only: bool = False,
    ):
        self.state = state
        self.name_only = name_only

    def __call__(
            self,
            file_id: str | int | list[str | int] | None = None,
            file_name: str = "",
            md5: str = "",
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_file = self.state.dao.table.get(
            name=FileTable.TABLE_NAME,
        )
        stmt = self.state.dao.select(
            t_file.c.id.label("file_id"),
            t_file.c.name.label("file_name"),
        )
        if not self.name_only:
            stmt = stmt.add_columns(
                t_file.c.ext.label("file_ext"),
                t_file.c.type.label("file_type"),
                t_file.c.md5.label("file_md5"),
                t_file.c.url.label("file_url"),
                t_file.c.extra.label("file_extra"),
                t_file.c.meta.label("file_meta"),
                t_file.c.wiki.label("file_wiki"),
                t_file.c.remark.label("file_remark"),
                t_file.c.created_by.label("user_id"),
                t_file.c.created_at.label("datetime"),
            )
        conditions = []
        if file_id:
            v_ = shared.util.list_(file_id)
            conditions.append(t_file.c.id.in_(v_))
        if file_name:
            conditions.append(t_file.c.name.like(f"%{file_name.strip()}%"))
        if md5:
            conditions.append(t_file.c.md5 == md5)
        if not conditions:
            raise ValueError("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(tx=tx) as tx_:
            return self.state.dao.list_(
                rows=tx_.execute(stmt),
            )


class QueryFileListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            file_id: str | int | list[str | int] | None = None,
            file_name: str = "",
            file_ext: str | list[str] | None = None,
            tx: sa.Connection | None = None,
            page_no: int = 1,
            page_size: int = 30,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30

        t_file = self.state.dao.table.get(
            name=FileTable.TABLE_NAME,
        )
        t_user = self.state.dao.table.get("user")
        t_chunk = self.state.dao.table.get(
            name=FileChunkTable.TABLE_NAME,
        )
        chunk_count = (
            sa.select(sa.func.count())
            .where(t_chunk.c.file_id == t_file.c.id)
            .scalar_subquery()
            .label("chunk_count")
        )
        stmt = self.state.dao.select(
            t_file.c.id.label("file_id"),
            t_file.c.name.label("file_name"),
            t_file.c.ext.label("file_ext"),
            t_file.c.type.label("file_type"),
            t_file.c.md5.label("file_md5"),
            t_file.c.url.label("file_url"),
            t_file.c.extra.label("file_extra"),
            t_file.c.wiki.label("file_wiki"),
            t_file.c.remark.label("file_remark"),
            t_file.c.created_at.label("datetime"),
            sa.func.coalesce(t_user.c.id, 0).label("user_id"),
            sa.func.coalesce(t_user.c.name, "").label("user_name"),
            chunk_count,
        ).select_from(
            t_file.outerjoin(
                t_user,
                t_user.c.id == t_file.c.created_by,
            )
        )
        conditions = []
        if file_id:
            v_ = shared.util.list_(file_id)
            conditions.append(t_file.c.id.in_(v_))
        if file_name:
            conditions.append(t_file.c.name.like(f"%{file_name.strip()}%"))
        if file_ext:
            v_ = shared.util.list_(file_ext)
            conditions.append(t_file.c.ext.in_(v_))
        stmt = stmt.where(*conditions)
        count_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_file.c.created_at.desc(),
            t_file.c.id.desc(),
        ).offset(
            (page_no - 1) * page_size,
        ).limit(
            page_size,
        )
        with self.state.dao.begin(tx=tx) as tx_:
            total = tx_.execute(count_stmt).scalar() or 0
            rows = tx_.execute(stmt)
            return total, self.state.dao.list_(rows=rows)


class AddFileToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_file = self.state.dao.table.get(
            name=FileTable.TABLE_NAME,
        )
        columns = set(t_file.c.keys())
        created_at = shared.util.date.now()
        values = []
        for item in shared.util.list_(data):
            value = {
                key: field_value
                for key, field_value in dict(item).items()
                if key in columns
            }
            value["id"] = value.get("id") or shared.sid.new()
            value["created_at"] = value.get("created_at") or created_at
            values.append(value)
        if not values:
            raise ValueError("文件数据不能为空")
        stmt = self.state.dao.insert(
            t_file,
            update=update,
        )
        with self.state.dao.begin(tx=tx) as tx_:
            for index in range(0, len(values), 500):
                tx_.execute(
                    stmt.values(values[index:index + 500]),
                )
        return values


class UpdateFileToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            tx: sa.Connection | None = None,
            *,
            expected_md5: str | None = None,
    ) -> None:
        items = shared.util.list_(data)
        if not items:
            raise ValueError("文件数据不能为空")
        t_file = self.state.dao.table.get(
            name=FileTable.TABLE_NAME,
        )
        fields = set(t_file.c.keys()) - {
            "id",
            "md5",
            "created_by",
            "created_at",
        }
        prepared = []
        for item in items:
            if not isinstance(item, dict):
                raise TypeError("文件数据必须是字典")
            file_id = item.get("id") or item.get("file_id")
            if not file_id:
                raise ValueError("file_id 不能为空")
            values = {
                key: value
                for key, value in item.items()
                if key in fields
            }
            if not values:
                raise ValueError("文件更新字段不能为空")
            prepared.append((file_id, values))
        stmt = self.state.dao.update(t_file)
        if expected_md5 is not None:
            stmt = stmt.where(t_file.c.md5 == expected_md5)
        with self.state.dao.begin(tx=tx) as tx_:
            for file_id, values in prepared:
                tx_.execute(
                    stmt.where(
                        t_file.c.id == file_id,
                    ).values(
                        **values,
                    ),
                )


class DeleteFileFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            file_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        ids = shared.util.list_(file_id)
        if not ids:
            raise ValueError("file_id 不能为空")
        t_file = self.state.dao.table.get(
            name=FileTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(t_file).where(
            t_file.c.id.in_(ids),
        )
        with self.state.dao.begin(tx=tx) as tx_:
            tx_.execute(stmt)


class QueryFileChunkFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            chunk_id: str | int | list[str | int] | None = None,
            file_id: str | int | list[str | int] | None = None,
            type_: Literal["file.text", "file.image", "file.table"]
            | list[Literal["file.text", "file.image", "file.table"]]
            | None = None,
            parent: bool = False,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        if not chunk_id and not file_id:
            raise ValueError("chunk_id 和 file_id 不能同时为空")

        t_file_chunk = self.state.dao.table.get(
            name=FileChunkTable.TABLE_NAME,
        )
        stmt = self.state.dao.select(
            t_file_chunk.c.id.label("chunk_id"),
            t_file_chunk.c.pid.label("chunk_pid"),
            t_file_chunk.c.type.label("chunk_type"),
            t_file_chunk.c.file_id.label("file_id"),
            t_file_chunk.c.keyword.label("keyword"),
            t_file_chunk.c.text.label("text"),
            t_file_chunk.c.embedding_text.label("embedding_text"),
            t_file_chunk.c.refs.label("refs"),
            t_file_chunk.c.created_by.label("user_id"),
            t_file_chunk.c.created_at.label("datetime"),
        )
        conditions = []
        if chunk_id:
            v_ = shared.util.list_(chunk_id)
            conditions.append(t_file_chunk.c.id.in_(v_))
        if file_id:
            v_ = shared.util.list_(file_id)
            conditions.append(t_file_chunk.c.file_id.in_(v_))
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_file_chunk.c.type.in_(v_))
        if parent:
            conditions.append(t_file_chunk.c.pid == 0)
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(tx=tx) as tx_:
            return self.state.dao.list_(
                rows=tx_.execute(stmt),
            )


class QueryFileChunkListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            file_id: str | int | None = None,
            type_: Literal["file.text", "file.image", "file.table"]
            | list[Literal["file.text", "file.image", "file.table"]]
            | None = None,
            tx: sa.Connection | None = None,
            page_no: int = 1,
            page_size: int = 30,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30

        t_file_chunk = self.state.dao.table.get(
            name=FileChunkTable.TABLE_NAME,
        )
        stmt = self.state.dao.select(
            t_file_chunk.c.id.label("chunk_id"),
            t_file_chunk.c.pid.label("chunk_pid"),
            t_file_chunk.c.type.label("chunk_type"),
            t_file_chunk.c.file_id.label("file_id"),
            t_file_chunk.c.keyword.label("keyword"),
            t_file_chunk.c.text.label("text"),
            t_file_chunk.c.created_by.label("user_id"),
            t_file_chunk.c.created_at.label("datetime"),
        )
        conditions = []
        if file_id:
            v_ = shared.util.list_(file_id)
            conditions.append(t_file_chunk.c.file_id.in_(v_))
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_file_chunk.c.type.in_(v_))
        stmt = stmt.where(*conditions)
        count_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_file_chunk.c.created_at.desc(),
            t_file_chunk.c.id.desc(),
        ).offset(
            (page_no - 1) * page_size,
        ).limit(
            page_size,
        )
        with self.state.dao.begin(tx=tx) as tx_:
            total = tx_.execute(count_stmt).scalar() or 0
            rows = tx_.execute(stmt)
            return total, self.state.dao.list_(rows=rows)


class AddFileChunkToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        data = shared.util.list_(data)
        if not data:
            raise Exception("数据不能为空")
        t_file_chunk = self.state.dao.table.get(
            name=FileChunkTable.TABLE_NAME,
        )
        stmt = self.state.dao.insert(
            t_file_chunk,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for i in range(0, len(data), 500):
                tx_.execute(
                    stmt.values(data[i:i + 500]),
                )


class DeleteFileChunkFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            chunk_id: str | int | list[str | int] | None = None,
            file_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
            *,
            type_: list[str] | None = None,
    ) -> None:
        if not chunk_id and not file_id:
            raise ValueError("chunk_id 和 file_id 不能同时为空")

        t_file_chunk = self.state.dao.table.get(
            name=FileChunkTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(t_file_chunk)
        conditions = []
        if chunk_id:
            v_ = shared.util.list_(chunk_id)
            conditions.append(t_file_chunk.c.id.in_(v_))
        if file_id:
            v_ = shared.util.list_(file_id)
            conditions.append(t_file_chunk.c.file_id.in_(v_))
        if type_ is not None:
            conditions.append(t_file_chunk.c.type.in_(type_))
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(tx=tx) as tx_:
            tx_.execute(stmt)


class _Vector:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def _embedding(
            self,
            text: str,
    ) -> list[float]:
        """将文本转换为向量。所有文件向量操作共用此实现。"""
        if self.state.embedder is None:
            raise ValueError("Embedding 服务未初始化")
        response = self.state.embedder.embed(text=text)
        if not isinstance(response, dict) or not response.get("data"):
            raise ValueError("Embedding 服务返回结果为空")
        embedding = response["data"][0]
        if isinstance(embedding, dict):
            embedding = embedding.get("embedding")
        if not isinstance(embedding, list) or not embedding:
            raise ValueError("Embedding 服务返回向量格式错误")
        return embedding

    def _rerank(
            self,
            text: str,
            rows: list[dict],
    ) -> list[dict]:
        """使用重排模型更新候选结果的分数并按分数降序排列。"""
        if self.state.reranker is None or not rows:
            return rows
        results = self.state.reranker(
            query=text,
            text=[str(row.get("text") or "") for row in rows],
            top_n=len(rows),
        )
        scores = {
            int(item.get("index", 0)): float(item.get("score") or 0)
            for item in results
        }
        for index, row in enumerate(rows):
            row["rerank_score"] = scores.get(index, 0)
        rows.sort(
            key=lambda row: row["rerank_score"],
            reverse=True,
        )
        return rows


class QueryFileFromVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    def __call__(
            self,
            file_id: str | int | list[str | int] | None = None,
            text: str = "",
            vector: str = "default",
            fields: list[str] | None = None,
            score: float = 0.8,
            limit: int = 100,
    ) -> list[dict]:
        if self.state.vector is None or not vector:
            return []
        filters = ["type == 'file'"]
        values = []
        for id_ in shared.util.list_(file_id):
            try:
                values.append(str(int(id_)))
            except (TypeError, ValueError):
                continue
        if file_id and not values:
            raise ValueError("file_id 必须包含至少一个数字ID")
        if values:
            filters.append(f"file_id in [{','.join(values)}]")
        filter_ = " AND ".join(filters)
        text = str(text or "").strip()
        if not text:
            return self.state.vector.query(
                collection=vector,
                filter_=filter_,
                fields=fields,
                limit=limit,
            )
        embedding = self._embedding(
            text=text,
        )
        rows = self.state.vector.search(
            emb=embedding,
            collection=vector,
            fields=fields,
            filter_=filter_,
            score=score,
            limit=limit,
        )
        list_ = self._rerank(
            text=text,
            rows=rows,
        )
        return list_


class AddFileToVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    def __call__(
            self,
            data: dict | list[dict],
            vector: str = "default",
    ) -> None:
        if not vector or self.state.vector is None:
            return
        values = []
        for item in shared.util.list_(data):
            file_id = item.get("id")
            if not file_id:
                raise ValueError("文件ID不能为空")
            text = str(item.get("text") or "").strip()
            values.append({
                "id": int(file_id),
                "pid": int(item.get("pid") or 0),
                "embedding": self._embedding(text),
                "type": "file",
                "file_id": int(file_id),
                "text": text,
            })
        if values:
            self.state.vector.upsert(
                data=values,
                collection=vector,
            )


class DeleteFileFromVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    def __call__(
            self,
            file_id: str | int | list[str | int],
            vector: str = "default",
    ) -> None:
        if not vector or self.state.vector is None:
            return
        ids = [int(v) for v in shared.util.list_(file_id)]
        if not ids:
            raise ValueError("file_id 不能为空")
        self.state.vector.delete(
            filter_=f"file_id in [{','.join(map(str, ids))}]",
            collection=vector,
        )


class QueryFileChunkFromVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    @staticmethod
    def _ids_expr(
            ids: str | int | list[str | int],
            field: str,
    ) -> str | None:
        values = []
        for id_ in shared.util.list_(ids):
            try:
                values.append(str(int(id_)))
            except (TypeError, ValueError):
                continue
        if not values:
            return None
        return f"{field} in [{','.join(values)}]"

    def __call__(
            self,
            text: str = "",
            vector: str = "default",
            chunk_id: str | int | list[str | int] | None = None,
            file_id: str | int | list[str | int] | None = None,
            fields: list[str] | None = None,
            type_: str | list[str] | None = None,
            score: float = 0.8,
            limit: int = 100,
    ) -> list[dict]:
        filter_ = None
        conditions = []
        if chunk_id:
            expr = self._ids_expr(chunk_id, "id")
            if expr:
                conditions.append(expr)
        if file_id:
            expr = self._ids_expr(file_id, "file_id")
            if expr:
                conditions.append(expr)
        if type_:
            v_ = shared.util.list_(type_)
            v_ = (
                f"type in [{','.join(["'" + str(v) + "'" for v in v_])}]"
            )
            conditions.append(v_)
        if conditions:
            filter_ = " AND ".join(conditions)
        embedding = self._embedding(
            text=text,
        )
        rows = self.state.vector.search(
            emb=embedding,
            collection=vector,
            fields=fields,
            filter_=filter_,
            score=score,
            limit=limit,
        )
        list_ = self._rerank(
            text=text,
            rows=rows,
        )
        return list_


class AddFileChunkToVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    def __call__(
            self,
            data: dict | list[dict],
            vector: str = "default",
    ) -> None:
        values = []
        for item in shared.util.list_(data):
            value = dict(item)
            value["id"] = int(value["id"])
            value["pid"] = int(value.get("pid") or 0)
            value["file_id"] = int(value["file_id"])
            text = str(value.get("text") or "").strip()
            value["text"] = text
            value["embedding"] = self._embedding(text)
            values.append(value)
        if values:
            self.state.vector.upsert(
                data=values,
                collection=vector,
            )


class DeleteFileChunkFromVector(_Vector):

    def __init__(
            self,
            state: State,
    ):
        super().__init__(state)

    def __call__(
            self,
            chunk_id: str | int | list[str | int] | None = None,
            file_id: str | int | list[str | int] | None = None,
            vector: str = "default",
    ) -> None:
        if not vector or self.state.vector is None:
            return
        clauses = []
        if chunk_id:
            ids = [int(v) for v in shared.util.list_(chunk_id)]
            clauses.append(f"id in [{','.join(map(str, ids))}]")
        if file_id:
            ids = [int(v) for v in shared.util.list_(file_id)]
            clauses.append(f"file_id in [{','.join(map(str, ids))}]")
        if not clauses:
            raise ValueError("chunk_id 和 file_id 不能同时为空")
        self.state.vector.delete(
            filter_=" AND ".join(clauses),
            collection=vector,
        )


class AddFileToGraph:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            graph: str = "default",
    ) -> list[dict]:
        if self.state.graph is None or not graph:
            return []
        values = []
        for item in shared.util.list_(data):
            value = dict(item)
            if not value.get("id"):
                raise ValueError("文件ID不能为空")
            value["id"] = int(value["id"])
            value["type"] = "file"
            value["label"] = "File"
            values.append(value)
        if not values:
            raise ValueError("文件数据不能为空")
        return self.state.graph.insert_node(
            data=values,
            graph=graph,
        )


class DeleteFileFromGraph:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            file_id: str | int | list[str | int],
            graph: str = "default",
    ) -> int:
        if self.state.graph is None or not graph:
            return 0
        ids = [
            int(id_)
            for id_ in shared.util.list_(file_id)
        ]
        if not ids:
            raise ValueError("file_id 不能为空")
        return self.state.graph.delete_node(
            data=ids,
            label="File",
            graph=graph,
        )


class FileStore:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_file_from_dao = QueryFileFromDao(state=self.state)
        self.query_file_list_from_dao = QueryFileListFromDao(state=self.state)
        self.add_file_to_dao = AddFileToDao(state=self.state)
        self.update_file_to_dao = UpdateFileToDao(state=self.state)
        self.delete_file_from_dao = DeleteFileFromDao(state=self.state)
        self.query_file_chunk_from_dao = QueryFileChunkFromDao(state=self.state)
        self.query_file_chunk_list_from_dao = QueryFileChunkListFromDao(state=self.state)
        self.add_file_chunk_to_dao = AddFileChunkToDao(state=self.state)
        self.delete_file_chunk_from_dao = DeleteFileChunkFromDao(state=self.state)
        self.query_file_from_vector = QueryFileFromVector(state=self.state)
        self.add_file_to_vector = AddFileToVector(state=self.state)
        self.delete_file_from_vector = DeleteFileFromVector(state=self.state)
        self.query_file_chunk_from_vector = QueryFileChunkFromVector(state=self.state)
        self.add_file_chunk_to_vector = AddFileChunkToVector(state=self.state)
        self.delete_file_chunk_from_vector = DeleteFileChunkFromVector(state=self.state)
        self.add_file_to_graph = AddFileToGraph(state=self.state)
        self.delete_file_from_graph = DeleteFileFromGraph(state=self.state)

