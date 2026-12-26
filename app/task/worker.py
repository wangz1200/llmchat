from __future__ import annotations

from app import shared
from app.service.file.base import (
    AddFileChunkToDao,
    AddFileChunkToVector,
    DeleteFileChunkFromDao,
    DeleteFileChunkFromVector,
    QueryFileFromDao,
)
from app.service.file.extractor import Extractor
from app.service.file.parser import FILE_PARSERS, SERVER_BASE_URL, parse_file
from app.service.task.base import QueryTaskFromDao
from app.state import State


_BASE_URL = SERVER_BASE_URL


class _Store:

    def __init__(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_task_from_dao = QueryTaskFromDao(
            state=self.state,
        )
        self.query_file_from_dao = QueryFileFromDao(
            state=self.state,
        )
        self.add_file_chunk_to_dao = AddFileChunkToDao(
            state=self.state,
        )
        self.delete_file_chunk_from_dao = DeleteFileChunkFromDao(
            state=self.state,
        )
        self.add_file_chunk_to_vector = AddFileChunkToVector(
            state=self.state,
        )
        self.delete_file_chunk_from_vector = DeleteFileChunkFromVector(
            state=self.state,
        )

    def log(
            self,
            task: dict,
            remark: str,
            status: str = "running",
    ) -> None:
        dao = self.state.dao
        stmt = dao.insert(
            dao.table.get("task_log"),
            update=None,
        ).values(
            id=shared.sid.new(),
            task_id=task["task_id"],
            status=status,
            remark=remark,
            created_by=task["user_id"],
            created_at=shared.util.date.now(),
        )
        dao.execute(stmt)

    def replace_chunks(
            self,
            file_id: int,
            types: list[str],
            chunks: list[dict],
            vector: str,
    ) -> None:
        """先写入新知识向量，数据库提交后仅清理被替换的旧切片向量。"""
        dao = self.state.dao
        table = dao.table.get("file_chunk")
        stmt = dao.select(
            table.c.id,
        ).where(
            table.c.file_id == file_id,
            table.c.type.in_(types),
        )
        points = [
            {
                "id": chunk["id"],
                "pid": chunk["pid"],
                "file_id": file_id,
                "type": chunk["type"],
                "text": chunk["keyword"],
            }
            for chunk in chunks
            if (
                chunk["type"] == "file.text" and
                chunk["keyword"]
            )
        ]
        try:
            if points:
                self.add_file_chunk_to_vector(
                    data=points,
                    vector=vector,
                )
            with dao.begin() as tx:
                old_ids = tx.execute(stmt).scalars().all()
                self.delete_file_chunk_from_dao(
                    file_id=file_id,
                    type_=types,
                    tx=tx,
                )
                self.add_file_chunk_to_dao(
                    data=chunks,
                    update=None,
                    tx=tx,
                )
        except Exception:
            if points:
                self.delete_file_chunk_from_vector(
                    chunk_id=[
                        point["id"]
                        for point in points
                    ],
                    vector=vector,
                )
            raise
        if old_ids:
            self.delete_file_chunk_from_vector(
                chunk_id=old_ids,
                vector=vector,
            )


class SyncFileTask:

    """同步文件的五要素及其向量，按需保存图片和表格索引。"""

    TYPE = "file.sync"
    SUPPORTED_EXTENSIONS = FILE_PARSERS.keys() - {"xlsx"}

    def __init__(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = _Store(
            state=self.state,
        )

    def _parse(
            self,
            file: dict,
            data: dict,
    ) -> str:
        file_id = str(file["file_id"])
        ext = file["file_ext"].strip().lstrip(".")
        if ext.lower() not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持同步的文件格式: {ext}")
        folder = self.state.file_dir / file_id
        html_path = parse_file(
            file_path=folder / f"{file_id}.{ext}",
            state=self.state,
            vlm=str(data.get("vlm") or "").strip(),
            rebuild=data.get("rebuild", True),
            base_url=f"{_BASE_URL}/file/{file_id}",
        )
        return str(html_path)

    def _chunks(
            self,
            file: dict,
            items: list[dict],
    ) -> list[dict]:
        """保留提取结果和原文的对应关系，补全图表访问地址和文件信息。"""
        file_id = file["file_id"]
        chunks = []
        created_at = shared.util.date.now()
        for item in items:
            text = item["text"]
            if item["type"] in {"file.image", "file.table"}:
                text = Extractor.media_url(
                    file_id=file_id,
                    src=text,
                )
            chunks.append({
                **item,
                "pid": 0,
                "file_id": file_id,
                "text": text,
                "created_by": file["user_id"],
                "created_at": created_at,
            })
        return chunks

    def _extract(
            self,
            file_id: int,
            html_path: str,
            types: list[str],
            extractor: Extractor,
    ) -> list[dict]:
        """按任务选定的类型提取五要素、图片名称和表格名称。"""
        items = extractor.run(
            html_path=html_path,
            types=types,
        )
        if (
            "file.text" in types and
            not any(
                item["keyword"]
                for item in items
                if item["type"] == "file.text"
            )
        ):
            raise ValueError(f"文件 {file_id} 未提取到有效五要素")
        if not items:
            raise ValueError(f"文件 {file_id} 未提取到所选类型的内容")
        return items

    def run(
            self,
            task_id: str | int,
    ) -> dict:
        tasks = self.store.query_task_from_dao(
            task_id=int(task_id),
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        stage = "校验同步参数"
        try:
            if task["task_type"] != self.TYPE:
                raise ValueError(f"不支持的任务类型: {task['task_type']}")
            data = task["task_data"]
            if not data.get("file_id"):
                raise ValueError("文件同步任务缺少 file_id")
            file_ids = list(
                dict.fromkeys(
                    int(value)
                    for value in shared.util.list_(data["file_id"])
                )
            )
            if min(file_ids) <= 0:
                raise ValueError("file_id 必须为正整数")
            types = shared.util.list_(data.get("type_", "file.text"))
            if (
                not types or
                not set(types) <= {"file.text", "file.image", "file.table"}
            ):
                raise ValueError("同步类型仅支持 file.text、file.image、file.table")
            llm = str(data.get("llm") or "").strip()
            if not llm:
                raise ValueError("文件同步任务缺少 llm")
            vector = data.get("vector", "")
            if not vector:
                raise ValueError("向量库参数不能为空")
            stage = "查询同步文件"
            files = {
                file["file_id"]: file
                for file in self.store.query_file_from_dao(file_id=file_ids)
            }
            missing = set(file_ids) - files.keys()
            if missing:
                raise ValueError(f"文件不存在: {sorted(missing)}")
            extractor = None
            results = []
            for file_id in file_ids:
                file = files[file_id]
                target = f"文件 {file_id}（{file['file_name']}）"
                ext = file["file_ext"].strip().lstrip(".").lower()
                if ext not in self.SUPPORTED_EXTENSIONS:
                    self.store.log(
                        task=task,
                        remark=f"跳过{target}，不支持同步 {ext} 格式",
                    )
                    continue
                if extractor is None:
                    stage = "初始化提取模型"
                    extractor = Extractor(
                        llm=self.state.lm[llm].to_langchain(
                            thinking=bool(data.get("thinking", False)),
                            temperature=float(data.get("temperature", 0)),
                        ),
                        chunk_size=int(data.get("chunk_size", 3000)),
                    )
                stage = f"解析{target}"
                self.store.log(
                    task=task,
                    remark=f"开始{stage}",
                )
                html_path = self._parse(
                    file=file,
                    data=data,
                )
                stage = f"提取{target}的内容"
                self.store.log(
                    task=task,
                    remark=f"开始{stage}",
                )
                items = self._extract(
                    file_id=file_id,
                    html_path=html_path,
                    types=types,
                    extractor=extractor,
                )
                chunks = self._chunks(
                    file=file,
                    items=items,
                )
                stage = f"保存{target}的提取结果和向量"
                self.store.replace_chunks(
                    file_id=file_id,
                    types=types,
                    chunks=chunks,
                    vector=vector,
                )
                knowledge_count = sum(
                    1
                    for chunk in chunks
                    if (
                        chunk["type"] == "file.text" and
                        chunk["keyword"]
                    )
                )
                results.append({
                    "file_id": file_id,
                    "chunk_count": len(chunks),
                    "knowledge_count": knowledge_count,
                })
                self.store.log(
                    task=task,
                    remark=f"文件 {file_id} 同步完成，知识点 {knowledge_count} 条",
                )
        except Exception as ex:
            try:
                self.store.log(
                    task=task,
                    remark=f"{stage}失败（{type(ex).__name__}）：{ex}",
                    status="error",
                )
            except Exception as log_error:
                ex.add_note(f"写入任务日志失败：{log_error}")
            raise
        return {
            "files": results,
            "chunk_count": sum(
                item["chunk_count"]
                for item in results
            ),
            "knowledge_count": sum(
                item["knowledge_count"]
                for item in results
            ),
        }
