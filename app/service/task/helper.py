from __future__ import annotations

import json
import logging
import os
import httpx
from pathlib import Path

from app import shared
from app.state import State
from .base import TaskStore


logger = logging.getLogger(__name__)


class TaskWorker:

    def __init__(
            self,
            config: str | Path,
            poll_timeout: int = 5,
    ):
        self.state = State.load_from_config_file(
            file_path=config
        )
        from app import service
        service.init(
            state=self.state,
        )
        self.store = TaskStore(
            state=self.state,
        )
        self.queue_name = self.state.config.redis.name
        self.poll_timeout = max(int(poll_timeout), 1)

    def _add_log(
            self,
            task_id: int,
            status: str,
            remark: str,
            created_by: int,
    ) -> None:
        self.store.add_task_log_to_dao(
            data={
                "id": shared.sid.new(),
                "task_id": task_id,
                "status": status,
                "remark": remark,
                "created_by": created_by,
                "created_at": shared.util.date.now(),
            },
        )

    def process(
            self,
            task_data: dict,
    ) -> None:
        task_id = int(task_data.get("id") or task_data.get("task_id") or 0)
        if not task_id:
            raise ValueError("队列任务缺少 task_id")
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        created_by = int(task.get("user_id") or 0)
        self.store.update_task_to_dao(
            data={"id": task_id, "status": "running", "remark": "任务执行中"},
        )
        self._add_log(
            task_id=task_id,
            status="running",
            remark="任务开始执行",
            created_by=created_by,
        )
        try:
            token = str(task_data.get("token") or "").strip()
            if not token:
                raise ValueError("队列任务缺少认证 Token")
            port = self.state.config.server.port
            base_url = f"http://127.0.0.1:{port}"
            response = httpx.post(
                f"{base_url}/task/run",
                headers={"Authorization": token},
                json={"task_id": task_id},
                timeout=None,
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict) or int(result.get("code", -1)) != 0:
                raise RuntimeError(
                    str(result.get("msg") if isinstance(result, dict) else result)
                )
            result = result.get("data")
            remark = json.dumps(result, ensure_ascii=False, default=str)
            self.store.update_task_to_dao(
                data={"id": task_id, "status": "finished", "remark": remark},
            )
            self._add_log(
                task_id=task_id,
                status="finished",
                remark="同步任务完成",
                created_by=created_by,
            )
        except Exception as ex:
            self.store.update_task_to_dao(
                data={"id": task_id, "status": "error", "remark": str(ex)},
            )
            self._add_log(
                task_id=task_id,
                status="error",
                remark=str(ex),
                created_by=created_by,
            )
            raise

    def run_once(self) -> bool:
        item = self.state.redis.pop(
            names=self.queue_name,
            timeout=self.poll_timeout,
        )
        if not item:
            return False
        try:
            value = item[1]
            if isinstance(value, bytes):
                value = value.decode("utf-8")
            self.process(json.loads(value))
        except Exception:
            logger.exception("后台任务执行失败")
        return True

    def run(
            self,
            owner_pid: int = 0,
    ) -> None:
        if self.state is None:
            self.initialize()
        while not owner_pid or self._process_is_running(owner_pid):
            self.run_once()

    @staticmethod
    def _process_is_running(pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            try:
                exit_code = wintypes.DWORD()
                return bool(
                    ctypes.windll.kernel32.GetExitCodeProcess(
                        handle,
                        ctypes.byref(exit_code),
                    )
                ) and exit_code.value == 259
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return False
        return True


class SyncFileTask:

    def __init__(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = TaskStore(
            state=self.state,
        )
        from app.service.file import SyncFile
        self.sync_file = SyncFile(
            state=self.state,
        )

    def _log(
            self,
            task_id: int,
            user_id: int,
            remark: str,
    ) -> None:
        self.store.add_task_log_to_dao(
            data={
                "id": shared.sid.new(),
                "task_id": task_id,
                "status": "running",
                "remark": remark,
                "created_by": user_id,
                "created_at": shared.util.date.now(),
            },
        )

    def run(
            self,
            task_id: str | int,
    ) -> dict | None:
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        task_type = str(task.get("task_type") or "").strip().lower()
        if task_type != "file.sync":
            raise ValueError(f"不支持的任务类型: {task.get('task_type')}")
        task_id = int(task["task_id"])
        user_id = int(task.get("user_id") or 0)
        data = task.get("task_data") or {}
        file_id = data.get("file_id")
        if not file_id:
            raise ValueError("文件同步任务缺少 file_id")
        llm = str(data.get("llm") or "").strip()
        vlm = str(data.get("vlm") or "").strip()
        if not llm:
            raise ValueError("文件同步任务缺少 llm")
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark="开始解析和提取文档内容",
        )
        result = self.sync_file(
            file_id=file_id,
            rebuild=bool(data.get("rebuild", True)),
            chunk_size=int(data.get("chunk_size", 3000)),
            split_size=int(data.get("split_size", 300)),
            overlap=int(data.get("overlap", 30)),
            vector=str(data.get("vector", "default")),
            llm=llm,
            vlm=vlm,
            type_=data.get("type_"),
        )
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark="文档解析、提取、数据库和向量库同步完成",
        )
        return result

