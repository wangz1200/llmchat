import json
from pathlib import Path
from xml.etree.ElementTree import Element, fromstring, tostring

import sqlalchemy as sa

from .base import *


class SearchVectorTool(Tool):

    name = "vector.search"
    description = "在向量数据库中检索信息。"
    registered = True
    window_size = 100
    fields = {
        "kb": ["id", "pid", "type", "file_id", "text", ],
        "db": ["id", "db", "column", "text", ],
    }

    def collection_config(
            self,
            collection_name: str,
    ):
        for collection in self.state.config.vector.collection:
            if collection.name == collection_name:
                return collection
        raise KeyError(f"vector collection 不存在: {collection_name}")

    def parse_fields(
            self,
            vector: str,
    ) -> list[str]:
        collection = self.collection_config(vector)
        type_ = str(collection.type or "").strip().lower()
        try:
            return self.fields[type_]
        except KeyError as ex:
            raise ValueError(
                f"不支持的 vector collection 类型: {type_!r}"
            ) from ex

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
                "rerank_score": item.get("rerank_score"),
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

    def build_context(
            self,
            results: list[dict],
            references: list[dict],
    ) -> str:
        groups = {}
        for result, reference in zip(results, references):
            chunk_type = str(result.get("type") or "")
            if chunk_type.startswith("file."):
                chunk_type = chunk_type.removeprefix("file.")
            file_id = str(result.get("file_id") or "")
            group = groups.setdefault(
                (file_id, chunk_type),
                {
                    "file_id": file_id,
                    "file_name": str(reference.get("file_name") or ""),
                    "chunks": [],
                },
            )
            chunk_id = str(result.get("id") or "")
            group["chunks"].append((chunk_id, str(result.get("text") or "")))

        chunks = []
        for group in groups.values():
            group["chunks"].sort(
                key=lambda item: (
                    0 if item[0].isdigit() else 1,
                    int(item[0]) if item[0].isdigit() else item[0],
                ),
            )
            attributes = {
                "file_id": group["file_id"],
                "file_name": group["file_name"],
            }
            element = Element("file", attributes)
            for index, (chunk_id, text) in enumerate(group["chunks"]):
                chunk = Element(
                    "chunk",
                    {"chunk_id": chunk_id},
                )
                chunk.text = text
                if index < len(group["chunks"]) - 1:
                    chunk.tail = "\n\n"
                element.append(chunk)
            chunks.append(tostring(element, encoding="unicode"))
        return "".join(chunks)

    def rank_context(
            self,
            context: str,
            query: str,
            limit: int,
    ) -> str:
        root = fromstring(f"<root>{context}</root>")
        elements = root.findall("file")
        if self.state.reranker is not None and elements:
            ranked = self.state.reranker(
                query=query,
                text=["".join(element.itertext()) for element in elements],
                top_n=len(elements),
            )
            scored_elements = []
            for item in ranked:
                index = int(item.get("index", -1))
                if not 0 <= index < len(elements):
                    continue
                score = float(item.get("score") or 0)
                element = elements[index]
                scored_elements.append((score, element))
            elements = [
                element
                for _, element in sorted(
                    scored_elements,
                    key=lambda item: item[0],
                    reverse=True,
                )
            ]
        if limit:
            elements = elements[:limit]
        return "".join(
            tostring(element, encoding="unicode")
            for element in elements
        )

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

    def resolve_parent_chunks(
            self,
            results: list[dict],
    ) -> list[dict]:
        parent_ids = {
            int(item["pid"])
            for item in results
            if str(item.get("type") or "") == "file.text"
            and int(item.get("pid") or 0) > 0
        }
        parents = {}
        if parent_ids:
            if self.state.dao is None:
                raise RuntimeError("读取正文父级 chunk 需要数据库连接")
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
            ).where(table.c.id.in_(sorted(parent_ids)))
            parents = {
                int(row["id"]): row
                for row in self.state.dao.list_(
                    rows=self.state.dao.execute(stmt),
                )
            }

        unique = {}
        for item in results:
            if str(item.get("type") or "") == "file.text":
                parent_id = int(item.get("pid") or 0)
                if parent_id:
                    parent = parents.get(parent_id)
                    if parent is None:
                        raise LookupError(f"正文父级 chunk 不存在: {parent_id}")
                    item = {
                        **parent,
                        "distance": item.get("distance"),
                    }
            key = (
                str(item.get("type") or ""),
                str(item.get("file_id") or ""),
                str(item.get("id") or ""),
            )
            unique.setdefault(key, item)
        return list(unique.values())

    def run(
            self,
            text: Annotated[str, Field(description="关键字")],
            vector: Annotated[str, Field(description="已配置的 Milvus collection 名称")],
            limit: Annotated[int, Field(description="重排后最大返回数量；0 表示返回全部")] = 10,
            score: Annotated[float, Field(description="相似度分数")] = 0.5,
            types: Annotated[
                str | list[str] | None,
                Field(description="要检索的文档类型，如 file.topic file.text file.image file.table；留空时不添加类型过滤"),
            ] = None,
            file_id: Annotated[
                int | str | list[int | str] | None,
                Field(description="限定检索的文件 ID，可传单个或多个；留空时不按文件过滤"),
            ] = None,
    ) -> str:
        text = str(text or "").strip()
        if not text:
            raise ValueError("关键字不能为空")
        collection = str(vector).strip()
        if not collection:
            raise ValueError("vector collection 名称不能为空")
        limit = int(limit)
        if limit < 0:
            raise ValueError("limit 不能小于 0")
        window_limit = self.window_size
        filters = []
        if types:
            values = types if isinstance(types, list) else str(types).split(",")
            list_ = [
                str(v).strip()
                for v in values
                if str(v).strip()
            ]
            if list_:
                type_values = ",".join(
                    json.dumps(v, ensure_ascii=False)
                    for v in list_
                )
                filters.append(f"type in [{type_values}]")
        if file_id is not None:
            raw_ids = file_id if isinstance(file_id, list) else [file_id]
            file_ids = []
            for value in raw_ids:
                try:
                    parsed_id = int(value)
                except (TypeError, ValueError) as ex:
                    raise ValueError(f"file_id 必须是整数: {value!r}") from ex
                if parsed_id <= 0:
                    raise ValueError("file_id 必须大于 0")
                if parsed_id not in file_ids:
                    file_ids.append(parsed_id)
            if not file_ids:
                raise ValueError("file_id 列表不能为空")
            filters.append(f"file_id in [{','.join(map(str, file_ids))}]")
        filter_ = " AND ".join(filters) or None
        res = self.state.embedder.embed(
            text=text,
        )
        embed = (
            res.get("data")
            if isinstance(res, dict)
            else None
        )
        if not isinstance(embed, list) or not embed:
            raise ValueError("Embedding 服务返回结果为空")
        embedding = embed[0]
        query_vector = (
            embedding.get("embedding")
            if isinstance(embedding, dict)
            else embedding
        )
        if not isinstance(query_vector, list) or not query_vector:
            raise ValueError("Embedding 服务返回向量格式错误")
        fields = self.parse_fields(
            vector=collection,
        )
        results = []
        search_offset = 0
        while True:
            window = self.state.vector.search(
                emb=query_vector,
                collection=collection,
                fields=fields,
                filter_=filter_,
                limit=window_limit,
                score=score,
                offset=search_offset,
            )
            if not window:
                break
            results.extend(window)
            search_offset += len(window)
            if len(window) < window_limit:
                break
        if not results:
            return ""
        results = self.resolve_parent_chunks(results)
        references = self.build_references(
            results=results,
            collection=collection,
        )
        context = self.build_context(
            results=results,
            references=references
        )
        return self.rank_context(
            context=context,
            query=text,
            limit=limit,
        )


class SearchFileTopic(Tool):

    name = "vector.file.topic.search"
    description = "在 file.topic 向量中检索相似主题，返回去重后的主题名称。"
    registered = True
    window_size = 100

    def run(
            self,
            text: Annotated[str, Field(description="用户问题或主题描述")],
            vector: Annotated[str, Field(description="已配置的 Milvus collection 名称")],
            limit: Annotated[int, Field(description="最多返回的主题数；0 表示返回全部")] = 10,
            score: Annotated[float, Field(description="向量相似度阈值")] = 0.7,
    ) -> list[str]:
        text = str(text or "").strip()
        collection = str(vector or "").strip()
        limit = int(limit)
        if not text:
            raise ValueError("检索内容不能为空")
        if not collection:
            raise ValueError("vector collection 名称不能为空")
        if limit < 0:
            raise ValueError("limit 不能小于 0")

        result = self.state.embedder.embed(text=text)
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or not data:
            raise ValueError("Embedding 服务返回结果为空")
        embedding = data[0]
        query = embedding.get("embedding") if isinstance(embedding, dict) else embedding
        if not isinstance(query, list) or not query:
            raise ValueError("Embedding 服务返回向量格式错误")

        rows = []
        offset = 0
        size = limit or self.window_size
        while True:
            batch = self.state.vector.search(
                emb=query,
                collection=collection,
                fields=["id", "type", "file_id", "text"],
                filter_='type == "file.topic"',
                limit=size,
                score=float(score),
                offset=offset,
            )
            if not batch:
                break
            rows.extend(batch)
            if limit or len(batch) < size:
                break
            offset += len(batch)
        topics = []
        for row in rows:
            topic = str(row.get("text") or "").strip()
            if topic and topic not in topics:
                topics.append(topic)
        return topics
