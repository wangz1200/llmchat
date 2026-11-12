from __future__ import annotations

import json
from typing import Annotated
from xml.etree.ElementTree import Element, SubElement, tostring
from langchain_core.tools import StructuredTool, ToolException
from pydantic import Field

from app import shared
from app.state import State
from app.service.file.base import (
    QueryFileChunkFromDao,
    QueryFileChunkFromVector,
    QueryFileFromDao,
    QueryFileListFromDao,
)


class Knowledge:

    NAME = "search_knowledge"
    DESCRIPTION = (
        "按问题检索满足相似度阈值的全部文件片段，一次返回结果。"
        "chunk 可组合正文、图片和表格类型，多个类型使用英文逗号分隔。"
        "正文命中子片段时回溯父片段并去重，文件按首次召回顺序分组。"
        "返回 XML 字符串，根节点为 <files>，每个 <file> 的 d 属性为文件 ID，name 属性为文件名。"
        "每个 <file> 内包含 <chunk id=\"片段ID\">片段内容</chunk>，按片段 ID 的数值升序排列。"
        "正文片段的内容为正文，图片和表格片段的内容为资源地址。"
        "没有匹配片段时返回空的 <files />。"
    )

    def __init__(
            self,
            state: State,
            score: float = 0.5,
            vector: str = "kb",
            model: str = "default",
            thinking: bool = False,
            temperature: float = 0.6,
    ):
        self.state = state
        self.score = score
        self.vector = vector
        self.query_file_from_dao = QueryFileFromDao(
            state=self.state,
        )
        self.query_file_chunk_from_dao = QueryFileChunkFromDao(
            state=self.state,
        )

    def _search(
            self,
    ):
        ...

    def _review(
            self,
    ):
        ...

    def __call__(
            self,
            query: Annotated[
                str,
                Field(min_length=1, description="用于检索片段的完整问题或主题关键词"),
            ],
            chunk: Annotated[
                str,
                Field(
                    min_length=1,
                    description="片段类型：file.text 为正文，file.image 为图片，file.table 为表格；多个类型用英文逗号分隔，例如 file.text,file.table",
                ),
            ] = "file.text",
    ) -> str:
        result = Element("files")
        chunk_types = list(dict.fromkeys(
            value.strip() for value in shared.util.list_(chunk)
        ))
        if not chunk_types or not set(chunk_types).issubset({"file.text", "file.image", "file.table"}):
            raise ValueError("chunk 仅支持 file.text、file.image、file.table，多个类型用英文逗号分隔")
        filter_ = f"type in {json.dumps(chunk_types)}"
        embedding = self.state.embedder.embed(
            text=query,
        )["data"][0]["embedding"]
        hits = self.state.vector.search_all(
            emb=embedding,
            collection=self.vector,
            fields=["id", "pid", "file_id"],
            filter_=filter_,
            score=self.score,
            nprobe=16,
        )
        if not hits:
            return tostring(result, encoding="unicode")

        pairs = list(dict.fromkeys(
            (int(hit["file_id"]), int(hit["pid"]) or int(hit["id"]))
            for hit in hits
        ))
        chunks = {}
        for start in range(0, len(pairs), 1000):
            batch = pairs[start:start + 1000]
            rows = self.query_file_chunk_from_dao(
                chunk_id=list(dict.fromkeys(chunk_id for _, chunk_id in batch)),
                file_id=list(dict.fromkeys(file_id for file_id, _ in batch)),
                type_=chunk_types,
                parent=True,
            )
            chunks.update({
                (int(row["file_id"]), int(row["chunk_id"])): row
                for row in rows
            })
        file_chunks = {}
        for file_id, chunk_id in pairs:
            file_chunks.setdefault(file_id, []).append(chunk_id)
        file_ids = list(file_chunks)
        names = {}
        for start in range(0, len(file_ids), 1000):
            rows = self.query_file_from_dao(file_id=file_ids[start:start + 1000])
            names.update({
                int(row["file_id"]): row["file_name"]
                for row in rows
            })
        for file_id, chunk_ids in file_chunks.items():
            file = SubElement(
                result,
                "file",
                d=str(file_id),
                name=names[file_id],
            )
            for chunk_id in sorted(chunk_ids):
                SubElement(file, "chunk", id=str(chunk_id)).text = chunks[(file_id, chunk_id)]["text"]
        return tostring(result, encoding="unicode")

