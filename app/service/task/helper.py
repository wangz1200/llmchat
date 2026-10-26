from __future__ import annotations

import asyncio
import json
import logging
import os
import httpx
from pathlib import Path

from app import shared
from app.state import State
from .base import Task, TaskStore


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


class SyncFileTask(Task):

    TASK_TYPE = "file.sync"

    def __init__(
            self,
            state: State,
    ) -> None:
        super().__init__(
            state=state,
        )
        from app.service.file import SyncFile
        self.sync_file = SyncFile(
            state=self.state,
        )

    def _kb_collection(self) -> str:
        """取配置中的知识库向量集合名称，未配置时回退 default。"""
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
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        task_type = str(task.get("task_type") or "").strip().lower()
        if task_type != self.TASK_TYPE:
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
        vector = str(data.get("vector") or "").strip()
        if vector in ("", "default"):
            vector = self._kb_collection()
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
            vector=vector,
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


class GenerateReportTask(Task):

    TASK_TYPE = "report.generate"
    EVIDENCE_TOOLS = (
        "query",
        "database",
    )
    TYPE_LABELS = {
        "single": "单井",
        "group": "井组",
        "block": "区块",
    }

    def __init__(
            self,
            state: State,
    ) -> None:
        super().__init__(
            state=state,
        )
        from app.service.report import report as report_service
        self.report = report_service

    def build_requirements(
            self,
            name: str,
            type_: str,
            object_: str,
            period: str,
            content: str,
            theme: str,
    ) -> str:
        sections = [
            f"报告名称：{name}",
            f"报告主旨：{theme}",
            f"报告类型：{self.TYPE_LABELS.get(type_, type_ or '未指定')}",
        ]
        if object_:
            sections.append(f"分析对象：{object_}")
        if period:
            sections.append(f"分析时段：{period}")
        if content:
            sections.append(f"内容要求：{content}")
        sections.append(
            "要求：围绕主旨检索知识库，事实和数据必须来自资料；"
            "资料不足时写“资料不足”，不要用常识补齐。"
        )
        return "\n".join(sections)

    async def _generate(
            self,
            topic: str,
            requirements: str,
            template: str,
            template_path: str,
            llm: str,
            thinking: bool = False,
    ) -> tuple[str, list[str]]:
        from app.service.report.help import ReportGraph
        graph = ReportGraph(state=self.state)
        return await graph.generate(
            topic=topic,
            requirements=requirements,
            template=template,
            template_path=template_path,
            model=llm,
            thinking=thinking,
        )

    def run(
            self,
            task_id: str | int,
            authorization: str = "",
    ) -> dict:
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task = tasks[0]
        task_type = str(task.get("task_type") or "").strip().lower()
        if task_type != self.TASK_TYPE:
            raise ValueError(f"不支持的任务类型: {task.get('task_type')}")
        task_id = int(task["task_id"])
        user_id = int(task.get("user_id") or 0)
        data = shared.util.dict_(task.get("task_data"))
        name = str(data.get("name") or task.get("task_name") or "").strip()
        if not name:
            raise ValueError("报告任务缺少报告名称")
        type_ = str(data.get("type") or "").strip().lower()
        object_ = str(data.get("object") or "").strip()
        period = str(data.get("period") or "").strip()
        content = str(data.get("content") or "").strip()
        if not content and not object_:
            raise ValueError("报告任务缺少生成要求或分析对象")
        theme = str(data.get("theme") or "").strip()
        if not theme:
            theme = content
        if not theme:
            theme = f"{name}（{object_}）" if object_ else name
        llm = str(data.get("llm") or "").strip()
        if not llm:
            raise ValueError("报告任务缺少 llm")
        max_tokens = int(data.get("max_tokens") or 0)
        recursion_limit = int(data.get("recursion_limit") or 40)
        thinking = bool(data.get("thinking", False))
        template_id = int(data.get("template_id") or 0)
        report_id = int(data.get("report_id") or 0)
        update = None
        if report_id:
            update = True
        else:
            report_id = shared.sid.new()
        template = ""
        template_path = ""
        if template_id:
            templates = self.report.store.query_report_template_from_dao(
                template_id=template_id,
            )
            if not templates:
                raise ValueError(f"报告模板不存在: {template_id}")
            template = str(templates[0].get("content") or "").strip()
            stored = str(templates[0].get("template_path") or "").strip()
            if stored:
                file_path = self.state.public_dir.parent / stored
                if file_path.is_file():
                    template_path = str(file_path.resolve())
            if not template and not template_path:
                raise ValueError(f"报告模板没有正文: {template_id}")
        requirements = self.build_requirements(
            name=name,
            type_=type_,
            object_=object_,
            period=period,
            content=content,
            theme=theme,
        )
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark="开始生成报告草稿",
        )
        text, tools = asyncio.run(self._generate(
            topic=theme,
            requirements=requirements,
            template=template,
            template_path=template_path,
            llm=llm,
            thinking=thinking,
        ))
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark=f"工具调用: {' → '.join(tools) if tools else '无'}",
        )
        if not set(tools) & set(self.EVIDENCE_TOOLS):
            raise ValueError(
                f"报告未获取任何证据（工具调用: {', '.join(tools) or '无'}），已终止"
            )
        if not text.strip():
            raise ValueError("模型未返回报告正文")
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark="报告草稿生成完成，正在保存",
        )
        self.report.store.add_report_to_dao(
            data={
                "id": report_id,
                "name": name,
                "type": type_,
                "status": "draft",
                "template_id": template_id,
                "task_id": task_id,
                "content": text,
                "path": "",
                "extra": {
                    "object": object_,
                    "period": period,
                    "llm": llm,
                    "prompt": content,
                },
                "remark": str(data.get("remark") or ""),
                "created_by": user_id,
            },
            update=update,
        )
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark="报告草稿已保存，正在生成 Word 文档",
        )
        file_path = self.report.make_report_path(
            report_id=report_id,
        )
        reference = (
            Path(self.state.public_dir).parent
            / "asset"
            / "report"
            / "reference.docx"
        )
        try:
            shared.file.parser.convert_markdown_to_docx(
                markdown=text,
                save_path=file_path,
                reference=reference if reference.is_file() else None,
            )
            from app.service.report.docx import apply_report_style
            apply_report_style(file_path)
        except Exception:
            Path(file_path).unlink(missing_ok=True)
            raise
        relative_path = self.report.relative_report_path(file_path)
        self.report.store.update_report_to_dao(
            data={
                "report_id": report_id,
                "path": relative_path,
            },
        )
        self._log(
            task_id=task_id,
            user_id=user_id,
            remark=f"Word 文档已生成: {relative_path}",
        )
        return {
            "report_id": report_id,
            "content_length": len(text),
            "path": relative_path,
            "tools": tools,
        }
