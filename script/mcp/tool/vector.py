import json
from pathlib import Path

import sqlalchemy as sa

from .base import *
from app.state.config import VectorCollection


class SearchVectorTool(Tool):

    name = "vector.search_vector"
    description = "在向量数据库中检索信息。"
    registered = True
    fields = {
        "kb": ["id", "pid", "type", "file_id", "text", ],
        "db": ["id", "db", "column", "text", ],
    }

    def configured_collections(self) -> list[VectorCollection]:
        collections = list(self.state.config.vector.collection or [])
        if collections:
            return collections
        return [
            VectorCollection(
                name=self.state.config.vector.name,
                type="kb",
                dim=self.state.config.vector.dim,
            )
        ]

    def collection_config(
            self,
            collection_name: str,
    ) -> VectorCollection:
        for collection in self.configured_collections():
            if collection.name == collection_name:
                return collection
        raise KeyError(f"vector collection 不存在: {collection_name}")

    def collection_name(
            self,
            type_: str,
    ) -> str:
        type_ = str(type_).strip()
        collections = self.configured_collections()
        for collection in collections:
            if str(collection.type).strip() == type_:
                return collection.name
        if len(collections) == 1:
            return collections[0].name
        raise KeyError(f"vector collection type 不存在: {type_}")

    def resolve_collection(
            self,
            vector: bool | str | None,
            type_: str = "kb",
    ) -> str:
        if vector is True or vector is None:
            return self.collection_name(type_)
        if vector is False:
            return ""
        if isinstance(vector, str):
            value = vector.strip()
            if not value:
                return self.collection_name(type_)
            lower = value.lower()
            if lower in {"true", type_}:
                return self.collection_name(type_)
            if lower in {"false", "none", "null"}:
                return ""
            if lower in {"kb", "db"}:
                return self.collection_name(lower)
            return value
        return str(vector)

    def parse_fields(
            self,
            vector: str,
    ) -> list[str] | None:
        collection = self.collection_config(vector)
        type_ = str(collection.type or "").strip().lower()
        return self.fields.get(
            type_,
            ["id", "pid", "type", "file_id", "text"],
        )

    def query_file_metadata(
            self,
            file_ids: list[int],
            collection: str = "",
    ) -> dict[int, dict]:
        """查询引用文档；关系库不可用时退回 Milvus 文件记录。"""
        id_set = set()
        for file_id in file_ids:
            try:
                value = int(file_id)
            except (TypeError, ValueError):
                continue
            if value:
                id_set.add(value)
        ids = sorted(id_set)
        if not ids:
            return {}
        metadata = {}
        if self.state.dao is not None:
            t_file = sa.table(
                "file",
                sa.column("id"),
                sa.column("name"),
                sa.column("ext"),
                sa.column("type"),
                sa.column("url"),
                sa.column("created_at"),
            )
            stmt = sa.select(
                t_file.c.id,
                t_file.c.name,
                t_file.c.ext,
                t_file.c.type,
                t_file.c.url,
                t_file.c.created_at,
            ).where(
                t_file.c.id.in_(ids),
            )
            try:
                rows = self.state.dao.execute(stmt)
                metadata.update({
                    int(row["id"]): row
                    for row in self.state.dao.list_(rows=rows)
                })
            except Exception:
                pass

        missing_ids = [file_id for file_id in ids if file_id not in metadata]
        if not missing_ids or not collection or self.state.vector is None:
            return metadata
        id_list = ", ".join(str(file_id) for file_id in missing_ids)
        try:
            rows = self.state.vector.query(
                collection=collection,
                filter_=f"file_id in [{id_list}] AND type == 'file'",
                fields=["file_id", "text"],
                limit=len(missing_ids),
            )
        except Exception:
            return metadata
        for row in rows:
            try:
                file_id = int(row.get("file_id") or 0)
            except (TypeError, ValueError):
                continue
            if not file_id:
                continue
            name = str(row.get("text") or "")
            metadata[file_id] = {
                "id": file_id,
                "name": name,
                "ext": Path(name).suffix,
                "type": "kb",
                "url": "",
                "created_at": 0,
            }
        return metadata

    def build_references(
            self,
            results: list[dict],
            collection: str = "",
    ) -> list[dict]:
        file_ids = []
        for item in results:
            try:
                file_id = int(item.get("file_id") or 0)
            except (TypeError, ValueError):
                file_id = 0
            if file_id:
                file_ids.append(file_id)
        files = self.query_file_metadata(
            file_ids,
            collection=collection,
        )
        image_ids = [
            int(item["id"])
            for item in results
            if str(item.get("type") or "") == "file.image"
            and str(item.get("id") or "").isdigit()
        ]
        images = self.query_image_metadata(image_ids)
        references = []
        for item in results:
            try:
                file_id = int(item.get("file_id") or 0)
            except (TypeError, ValueError):
                file_id = 0
            file_info = files.get(file_id, {})
            score = item.get("distance")
            try:
                score = float(score) if score is not None else None
            except (TypeError, ValueError):
                score = None
            chunk_id = item.get("id")
            parent_chunk_id = item.get("pid")
            try:
                chunk_id_int = int(chunk_id or 0)
            except (TypeError, ValueError):
                chunk_id_int = 0
            chunk_type = str(item.get("type") or "")
            content = str(item.get("text") or "")
            image_url = ""
            image_info = dict(images.get(chunk_id_int, {}))
            if chunk_type == "file.image" and file_id and content:
                image_url = str(image_info.get("url") or "")
                if image_url:
                    image_info["url"] = image_url
                    content = image_url
            references.append({
                "chunk_id": str(chunk_id or ""),
                "parent_chunk_id": str(parent_chunk_id or ""),
                "chunk_type": chunk_type,
                "content": content,
                "image_url": image_url,
                "image_info": image_info if image_url else {},
                "score": score,
                "file_id": str(file_id or ""),
                "file_name": str(file_info.get("name") or ""),
                "file_ext": str(file_info.get("ext") or ""),
                "file_type": str(file_info.get("type") or ""),
                "file_url": str(file_info.get("url") or ""),
                "download_url": (
                    f"/file/download?file_id={file_id}"
                    if file_id
                    else ""
                ),
                "created_at": int(file_info.get("created_at") or 0),
            })
        return references

    def query_image_metadata(self, chunk_ids: list[int]) -> dict[int, dict]:
        """从 file_chunk 补充模型提取的结构化图片信息。"""
        ids = sorted({int(item) for item in chunk_ids if int(item)})
        if not ids or self.state.dao is None:
            return {}
        table = sa.table(
            "file_chunk",
            sa.column("id"),
            sa.column("type"),
            sa.column("keyword"),
            sa.column("text"),
        )
        stmt = sa.select(
            table.c.id,
            table.c.keyword,
            table.c.text,
        ).where(
            table.c.id.in_(ids),
            table.c.type == "file.image",
        )
        try:
            rows = self.state.dao.list_(
                rows=self.state.dao.execute(stmt),
            )
        except Exception:
            return {}
        metadata = {}
        for row in rows:
            try:
                image_id = int(row.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if image_id:
                metadata[image_id] = {
                    "name": str(row.get("keyword") or ""),
                    "url": str(row.get("text") or ""),
                }
        return metadata

    def run(
            self,
            text: Annotated[str, Field(description="关键字")],
            vector: Annotated[bool | str, Field(description="待检索向量数据库")] = True,
            limit: Annotated[int, Field(description="最大返回数量")] = 5,
            threshold: Annotated[float, Field(description="相似度阈值")] = 0.5,
            filter_: Annotated[str, Field(description="Milvus 过滤表达式；知识库默认检索 file.text 和 file.image")] = "",
    ) -> str:
        text = str(text or "").strip()
        if not text:
            raise ValueError("关键字不能为空")
        if self.state.vector is None:
            raise ValueError("向量数据库连接未初始化")
        if self.state.embedder is None:
            raise ValueError("Embedding 服务未初始化")
        collection = self.resolve_collection(
            vector=vector,
        )
        if not collection:
            return "未启用向量数据库"
        embedding_response = self.state.embedder.embed(
            text=text,
        )
        embedding_data = (
            embedding_response.get("data")
            if isinstance(embedding_response, dict)
            else None
        )
        if not isinstance(embedding_data, list) or not embedding_data:
            raise ValueError("Embedding 服务返回结果为空")
        first_embedding = embedding_data[0]
        query_vector = (
            first_embedding.get("embedding")
            if isinstance(first_embedding, dict)
            else first_embedding
        )
        if not isinstance(query_vector, list) or not query_vector:
            raise ValueError("Embedding 服务返回向量格式错误")
        fields = self.parse_fields(
            vector=collection,
        )
        collection_type = str(
            self.collection_config(collection).type or ""
        ).strip().lower()
        if collection_type == "kb" and not str(filter_ or "").strip():
            filter_ = 'type in ["file.text", "file.image"]'
        results = self.state.vector.search(
            emb=query_vector,
            collection=collection,
            fields=fields,
            filter_=filter_ or None,
            limit=limit,
            score=threshold,
        )
        if not results:
            return "未检索到相关信息"
        references = self.build_references(
            results,
            collection=collection,
        )
        return json.dumps({
            "collection": collection,
            "query": text,
            "count": len(references),
            "references": references,
        }, ensure_ascii=False)


class _SearchDocumentContextTool(Tool):

    registered = False

    def __init__(
            self,
            state,
    ):
        super().__init__(state=state)
        self.search_vector = SearchVectorTool(state=state)

    def run(
            self,
            text: Annotated[str, Field(description="关键字")],
            vector: Annotated[bool | str, Field(description="待检索向量数据库")] = True,
            limit: Annotated[int, Field(description="最大返回数量")] = 5,
            threshold: Annotated[float, Field(description="相似度阈值")] = 0.5,
            filter_: Annotated[str, Field(description="Milvus 过滤表达式")] = "",
    ) -> str:
        payload = self.search_vector.run(
            text=text,
            vector=vector,
            limit=limit,
            threshold=threshold,
            filter_=filter_,
        )
        if not payload.startswith("{"):
            return payload
        data = json.loads(payload)
        references = data.get("references") or []
        ids = set()
        for item in references:
            for key in ("chunk_id", "parent_chunk_id"):
                value = str(item.get(key) or "")
                if value.isdigit() and int(value):
                    ids.add(int(value))
        if ids and self.state.dao is not None:
            table = sa.table(
                "file_chunk",
                sa.column("id"),
                sa.column("pid"),
                sa.column("type"),
                sa.column("file_id"),
                sa.column("keyword"),
                sa.column("text"),
            )
            stmt = sa.select(
                table.c.id,
                table.c.pid,
                table.c.type,
                table.c.file_id,
                table.c.keyword,
                table.c.text,
            ).where(table.c.id.in_(sorted(ids)))
            with self.state.dao.begin() as conn:
                rows = self.state.dao.list_(rows=conn.execute(stmt))
            by_id = {int(row["id"]): row for row in rows}
            for item in references:
                parent_id = str(item.get("parent_chunk_id") or "")
                chunk_id = str(item.get("chunk_id") or "")
                context_id = int(parent_id or chunk_id) if (parent_id or chunk_id).isdigit() else 0
                context = by_id.get(context_id) or by_id.get(int(chunk_id)) if chunk_id.isdigit() else None
                if context:
                    item["context"] = {
                        "chunk_id": str(context["id"]),
                        "parent_chunk_id": str(context["pid"] or 0),
                        "chunk_type": str(context["type"] or ""),
                        "file_id": str(context["file_id"] or ""),
                        "name": str(context["keyword"] or ""),
                        "text": str(context["text"] or ""),
                    }
        return json.dumps(data, ensure_ascii=False)


class _SearchTypedDocumentContextTool(_SearchDocumentContextTool):

    registered = False
    chunk_type = ""

    def run(
            self,
            text: Annotated[str, Field(description="关键字")],
            vector: Annotated[bool | str, Field(description="待检索向量数据库")] = True,
            limit: Annotated[int, Field(description="最大返回数量")] = 5,
            threshold: Annotated[float, Field(description="相似度阈值")] = 0.5,
    ) -> str:
        return super().run(
            text=text,
            vector=vector,
            limit=limit,
            threshold=threshold,
            filter_=f'type == "{self.chunk_type}"',
        )


class SearchTextDocumentContextTool(_SearchTypedDocumentContextTool):

    name = "vector.search_text"
    description = "检索正文分块并返回完整父级文档上下文。"
    registered = True
    chunk_type = "file.text"


class SearchImageDocumentContextTool(_SearchTypedDocumentContextTool):

    name = "vector.search_image"
    description = "检索图片分块并返回图片名称、地址和上下文。"
    registered = True
    chunk_type = "file.image"


class SearchTableDocumentContextTool(_SearchTypedDocumentContextTool):

    name = "vector.search_table"
    description = "检索表格分块并返回表格名称、地址和上下文。"
    registered = True
    chunk_type = "file.table"
