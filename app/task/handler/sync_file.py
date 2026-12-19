from __future__ import annotations

from app import shared
from app.agent import file as file_agent
from app.service.task.base import Task


class SyncFileTask(Task):
    """读取同步任务参数，调用独立 Agent，并将进度写入任务日志。"""

    TASK_TYPE = "file.sync"

    def _kb_collection(self) -> str:
        try:
            for item in self.state.config.vector.collection:
                if str(getattr(item, "type", "")).strip().lower() == "kb":
                    return str(item.name)
        except Exception:
            pass
        return "default"

    def run(
            self,
            task_id: str | int,
            authorization: str = "",
    ) -> dict | None:
        tasks = self.store.query_task_from_dao(task_id=task_id)
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        if str(task.get("task_type") or "").strip().lower() != self.TASK_TYPE:
            raise ValueError(f"不支持的任务类型: {task.get('task_type')}")
        task_id = int(task["task_id"])
        user_id = int(task.get("user_id") or 0)
        data = shared.util.dict_(task.get("task_data"))
        file_id = data.get("file_id")
        if not file_id:
            raise ValueError("文件同步任务缺少 file_id")
        llm = str(data.get("llm") or "").strip()
        if not llm:
            raise ValueError("文件同步任务缺少 llm")
        vector = str(data.get("vector") or "").strip()
        if vector in ("", "default"):
            vector = self._kb_collection()
        agent = file_agent.SyncFileAgent(
            state=self.state,
            file_id=file_id,
            model=llm,
            vlm=str(data.get("vlm") or "").strip(),
            thinking=bool(data.get("thinking", False)),
            temperature=float(data.get("temperature", 0.6)),
            rebuild=bool(data.get("rebuild", True)),
            chunk_size=int(data.get("chunk_size", 3000)),
            split_size=int(data.get("split_size", 300)),
            overlap=int(data.get("overlap", 30)),
            vector=vector,
            type_=data.get("type_"),
            task_id=task_id,
            user_id=user_id,
        )
        return agent.run()
