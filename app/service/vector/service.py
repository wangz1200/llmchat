from __future__ import annotations

from app import shared
from app.service.file.base import QueryFileFromDao
from app.state import State, state


class Vector:

    def __init__(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_file_from_dao = QueryFileFromDao(
            state=self.state,
            name_only=True,
        )

    def _embed(
            self,
            text: str,
    ) -> list[float]:
        data = self.state.embedder.embed(text=text)["data"]
        if not data:
            raise ValueError("Embedding 服务返回结果为空")
        item = data[0]
        embedding = (
            item.get("embedding") if isinstance(item, dict) else item
        )
        if (
            not isinstance(embedding, list) or
            not embedding
        ):
            raise ValueError("Embedding 响应格式错误")
        return embedding

    def _filter(
            self,
            kind: str,
            file_ids: set[int] | None,
    ) -> str:
        expression = f"type == \"{kind}\""
        if file_ids is not None:
            expression += " and file_id in [" + ",".join(map(str, sorted(file_ids))) + "]"
        return expression

    def query(
            self,
            text: str,
            wiki_score: float = 0.2,
            chunk_score: float = 0.5,
            files: str | int | list[str | int] | None = None,
    ) -> dict[str, list[dict]]:
        """按文件分组返回可序列化为 JSON 的检索结果。wiki_score 为 0 时直接检索正文。"""
        text = text.strip()
        if not text:
            return {"files": []}
        if (
            not 0 <= wiki_score <= 1 or
            not 0 <= chunk_score <= 1
        ):
            raise ValueError("wiki_score 和 chunk_score 必须在 0 到 1 之间")
        file_ids = None
        if files is not None:
            file_ids = {
                int(str(file_id))
                for file_id in shared.util.list_(files)
                if str(file_id).strip()
            }
            if not file_ids:
                return {"files": []}
        embedding = self._embed(text)
        vector = self.state.vector
        if wiki_score > 0:
            wiki = vector.search(
                emb=embedding,
                collection="kb",
                fields=["file_id"],
                filter_=self._filter("file.wiki", file_ids),
                limit=16_384,
                score=wiki_score,
            )
            matched = {
                int(row["file_id"])
                for row in wiki
            }
            if file_ids is not None:
                matched.intersection_update(file_ids)
            file_ids = matched
            if not file_ids:
                return {"files": []}
        filter_ = self._filter("file.text", file_ids)
        hits = vector.search(
            emb=embedding,
            collection="kb",
            fields=["id", "pid", "file_id"],
            filter_=filter_,
            limit=16_384,
            score=chunk_score,
            nprobe=128,
        )
        # 同一父片段可能被多个子片段命中，按最高相似度计分。
        scores = {}
        for hit in hits:
            file_id = int(hit["file_id"])
            if (
                file_ids is not None and
                file_id not in file_ids
            ):
                continue
            chunk_id = int(hit["pid"] or hit["id"])
            key = (file_id, chunk_id)
            score = float(hit["distance"])
            if (
                key not in scores or
                score > scores[key]
            ):
                scores[key] = score
        # 按 ID 分批读取完整正文，避免一次返回过多文本。
        chunk_ids = [
            chunk_id
            for _, chunk_id in scores
        ]
        result = []
        for start in range(0, len(chunk_ids), 512):
            batch = chunk_ids[start:start + 512]
            chunks = vector.query(
                collection="kb",
                fields=["id", "file_id", "text"],
                filter_=filter_ + " and id in [" + ",".join(map(str, batch)) + "]",
                limit=len(batch),
            )
            for chunk in chunks:
                file_id = int(chunk["file_id"])
                chunk_id = int(chunk["id"])
                score = scores.get((file_id, chunk_id))
                if (
                    score is None or
                    not chunk["text"]
                ):
                    continue
                result.append(
                    {
                        "file_id": file_id,
                        "chunk_id": chunk_id,
                        "text": chunk["text"],
                        "score": score,
                    },
                )
        result.sort(
            key=lambda row: (-row["score"], row["chunk_id"]),
        )
        grouped: dict[int, dict] = {}
        for row in result:
            file_id = row["file_id"]
            if file_id not in grouped:
                grouped[file_id] = {
                    "id": str(file_id),
                    "name": "",
                    "url": f"/file/download?file_id={file_id}",
                    "chunks": [],
                }
            grouped[file_id]["chunks"].append(
                {
                    "id": str(row["chunk_id"]),
                    "score": row["score"],
                    "text": row["text"],
                },
            )
        if grouped:
            for file in self.query_file_from_dao(
                file_id=list(grouped),
            ):
                grouped[int(file["file_id"])]["name"] = (
                    file["file_name"] or ""
                ).strip()
        return {"files": list(grouped.values())}


vector = Vector(
    state=state,
)

