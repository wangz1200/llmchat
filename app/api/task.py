"""任务接口。

提供任务与任务日志的增删改查、重置等路由。
"""

from __future__ import annotations

import fastapi as fa
from pydantic import BaseModel, Field

from app import shared
from app.api.base import Result
from app.service.task import (
    task as task_service,
)


class TaskItem(BaseModel):

    task_id: int = 0
    name: str
    type: str = ""
    status: str = "waitting"
    data: dict = Field(default_factory=dict)
    remark: str = ""
    created_by: int = 0
    created_at: int = 0


class TaskLogItem(BaseModel):

    log_id: int
    task_id: int
    status: str = ""
    remark: str = ""
    created_by: int = 0
    created_at: int = 0


class AddTaskReq(BaseModel):

    data: TaskItem | list[TaskItem]
    update: bool | None = None


class UpdateTaskReq(BaseModel):

    task_id: str | int
    name: str = ""
    type: str = ""
    status: str = ""
    data: dict = Field(default_factory=dict)
    remark: str = ""


class AddTaskLogReq(BaseModel):

    data: TaskLogItem | list[TaskLogItem]
    update: bool | None = None


class RunTaskReq(BaseModel):

    task_id: str | int
    rebuild: bool = True


class ResetTaskReq(BaseModel):

    task_id: str | int | list[str | int]


def _request_token(
        request: fa.Request,
) -> str:
    token = str(request.headers.get("authorization") or "").strip()
    if token:
        return token
    token = str(request.query_params.get("token") or "").strip()
    return f"Bearer {token}" if token else ""


async def query_task_req(
        task_id: str | int | None = None,
        name: str = "",
        type_: str | None = fa.Query(default=None, alias="type"),
        status: str | None = None,
) -> Result:
    res = Result()
    try:
        list_ = task_service.store.query_task_from_dao(
            task_id=task_id,
            name=name,
            type_=type_,
            status=status,
        )
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def query_task_list_req(
        task_id: str | int | None = None,
        task_name: str = "",
        task_type: str | None = None,
        task_status: str | None = None,
        page_no: int = 1,
        page_size: int = 30,
) -> Result:
    res = Result()
    try:
        total, list_ = task_service.store.query_task_list_from_dao(
            task_id=task_id,
            task_name=task_name,
            task_type=task_type,
            task_status=task_status,
            page_no=page_no,
            page_size=page_size,
        )
        res.data = {
            "total": total,
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def add_task_req(
        r: fa.Request,
        req: AddTaskReq,
) -> Result:
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise Exception("用户ID不能为空")

        datetime = shared.util.date.now()
        items = req.data if isinstance(req.data, list) else [req.data]
        task_ids = []
        data = []
        for item in items:
            task_id = item.task_id or shared.sid.new()
            task_ids.append(task_id)
            data.append({
                "id": task_id,
                "name": item.name,
                "type": item.type,
                "status": item.status,
                "data": item.data,
                "remark": item.remark,
                "created_by": user_id,
                "created_at": datetime,
            })

        task_service.add_task(
            data=data,
            update=req.update,
            token=_request_token(r),
        )
        res.data = {
            "task_ids": task_ids,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def update_task_req(
        req: UpdateTaskReq,
) -> Result:
    res = Result()
    try:
        values = req.model_dump(
            exclude={"task_id"},
            exclude_unset=True,
        )
        task_service.store.update_task_to_dao(
            data={
                "task_id": req.task_id,
                **values,
            },
        )
        res.msg = "更新任务成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def delete_task_req(
        task_id: str | int,
) -> Result:
    res = Result()
    try:
        task_service.store.delete_task_from_dao(task_id=task_id)
        res.msg = "删除任务成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def query_task_log_req(
        log_id: str | int | None = None,
        task_id: str | int | None = None,
) -> Result:
    res = Result()
    try:
        list_ = task_service.store.query_task_log_from_dao(
            log_id=log_id,
            task_id=task_id,
        )
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def query_task_log_list_req(
        log_id: str | int | None = None,
        task_id: str | int | None = None,
        status: str | None = None,
        page_no: int = 1,
        page_size: int = 30,
) -> Result:
    res = Result()
    try:
        total, list_ = task_service.store.query_task_log_list_from_dao(
            log_id=log_id,
            task_id=task_id,
            status=status,
            page_no=page_no,
            page_size=page_size,
        )
        res.data = {
            "total": total,
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def add_task_log_req(
        r: fa.Request,
        req: AddTaskLogReq,
) -> Result:
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise Exception("用户ID不能为空")

        datetime = shared.util.date.now()
        items = req.data if isinstance(req.data, list) else [req.data]
        log_ids = []
        data = []
        for item in items:
            log_id = item.log_id or shared.sid.new()
            log_ids.append(log_id)
            data.append({
                "id": log_id,
                "task_id": item.task_id,
                "status": item.status,
                "remark": item.remark,
                "created_by": user_id,
                "created_at": datetime,
            })

        task_service.store.add_task_log_to_dao(
            data=data,
            update=req.update,
        )
        res.data = {
            "log_ids": log_ids,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def reset_task_req(
        r: fa.Request,
        req: ResetTaskReq,
) -> Result:
    res = Result()
    try:
        task_service.reset_task(
            task_id=req.task_id,
            token=_request_token(r),
        )
        res.msg = "任务已加入执行队列"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def run_task_req(
        r: fa.Request,
        req: RunTaskReq,
) -> Result:
    res = Result()
    try:
        result = task_service.reset_task(
            task_id=req.task_id,
            token=_request_token(r),
        )
        res.data = result
        res.msg = "任务已加入执行队列"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/task",
        tags=["Task"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="",
        endpoint=query_task_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/list",
        endpoint=query_task_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="",
        endpoint=add_task_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="",
        endpoint=update_task_req,
        methods=["PUT"],
    )
    router.add_api_route(
        path="",
        endpoint=delete_task_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/log",
        endpoint=query_task_log_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/log/list",
        endpoint=query_task_log_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/log",
        endpoint=add_task_log_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/reset",
        endpoint=reset_task_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/run",
        endpoint=run_task_req,
        methods=["POST"],
    )
    app.include_router(
        router=router,
    )
