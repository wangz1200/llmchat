from __future__ import annotations

from typing import Annotated

import httpx

from .base import *
from script.mcp.auth import get_authorization


class AddTaskLogTool(Tool):

    name = "task_log_add"
    description = "向指定任务添加一条进度日志。"
    registered = True

    def __init__(
            self,
            state: State,
    ):
        super().__init__(
            state=state
        )
        self.url = f"http://127.0.0.1:{self.state.config.server.port}/task/log"

    def run(
            self,
            task_id: Annotated[str | int, Field(description="任务ID")],
            remark: Annotated[str, Field(description="任务日志描述")],
            status: Annotated[str, Field(description="任务日志状态")] = "",
    ) -> str:
        authorization = get_authorization()
        if not authorization:
            raise RuntimeError("MCP 请求未携带调用方 Authorization")

        response = httpx.post(
            self.url,
            headers={"Authorization": authorization},
            json={
                "data": {
                    "log_id": 0,
                    "task_id": task_id,
                    "status": status,
                    "remark": remark,
                },
            },
            timeout=10.0,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("code") != 0:
            raise RuntimeError(result.get("msg") or "添加任务日志失败")
        log_ids = (result.get("data") or {}).get("log_ids", [])
        return f"任务日志添加成功，log_ids={log_ids}"
