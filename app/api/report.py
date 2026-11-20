"""报告接口。

提供报告模板和报告的增删改查路由。
"""

from __future__ import annotations

from pathlib import Path

import fastapi as fa
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import shared
from app.api.base import Result
from app.service.report import (
    report as report_service,
)


class ReportItem(BaseModel):

    report_id: str | int = 0
    name: str = ""
    type: str = ""
    status: str = "draft"
    template_id: str | int = 0
    task_id: str | int = 0
    content: str = ""
    extra: dict = Field(default_factory=dict)
    remark: str = ""


class AddReportReq(BaseModel):

    data: ReportItem | list[ReportItem]
    update: bool | None = None


class UpdateReportReq(BaseModel):

    report_id: str | int
    name: str | None = None
    type: str | None = None
    status: str | None = None
    template_id: str | int | None = None
    task_id: str | int | None = None
    content: str | None = None
    extra: dict | None = None
    remark: str | None = None


class ReportTemplateItem(BaseModel):

    template_id: str | int = 0
    name: str = ""
    type: str = ""
    content: str = ""
    remark: str = ""


class AddReportTemplateReq(BaseModel):

    data: ReportTemplateItem | list[ReportTemplateItem]
    update: bool | None = None


class UpdateReportTemplateReq(BaseModel):

    template_id: str | int
    name: str | None = None
    type: str | None = None
    content: str | None = None
    remark: str | None = None


def _int_id(
        value: str | int | None,
        field: str,
) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError) as ex:
        raise ValueError(f"{field} 必须是整数") from ex


def _user_id(
        r: fa.Request,
) -> int:
    user_id = _int_id(r.session.get("user_id"), "user_id")
    if not user_id:
        raise ValueError("用户ID不能为空")
    return user_id


def add_report_template_req(
        r: fa.Request,
        req: AddReportTemplateReq,
) -> Result:
    res = Result()
    try:
        user_id = _user_id(r)
        values = []
        for item in shared.util.list_(req.data):
            data = item.model_dump()
            template_id = _int_id(data.pop("template_id", 0), "template_id")
            if template_id:
                data["id"] = template_id
            data["name"] = str(data.get("name") or "").strip()
            if not data["name"]:
                raise ValueError("报告模板名称不能为空")
            data["type"] = str(data.get("type") or "").strip().lower()
            data["created_by"] = user_id
            values.append(data)
        if not values:
            raise ValueError("报告模板不能为空")
        rows = report_service.store.add_report_template_to_dao(
            data=values,
            update=req.update,
        )
        res.data = {
            "template_ids": [row["id"] for row in rows],
        }
        res.msg = "新增报告模板成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def query_report_template_req(
        template_id: str | int | None = None,
        template_name: str = "",
        type_: str | None = fa.Query(default=None, alias="type"),
        user_id: str | int | None = None,
) -> Result:
    res = Result()
    try:
        list_ = report_service.store.query_report_template_from_dao(
            template_id=template_id,
            template_name=template_name,
            type_=type_,
            user_id=user_id,
        )
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def query_report_template_list_req(
        template_id: str | int | None = None,
        template_name: str = "",
        type_: str | None = fa.Query(default=None, alias="type"),
        user_id: str | int | None = None,
        page_no: int = 1,
        page_size: int = 30,
) -> Result:
    res = Result()
    try:
        total, list_ = report_service.store.query_report_template_list_from_dao(
            template_id=template_id,
            template_name=template_name,
            type_=type_,
            user_id=user_id,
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


def update_report_template_req(
        req: UpdateReportTemplateReq,
) -> Result:
    res = Result()
    try:
        values = req.model_dump(
            exclude={"template_id"},
            exclude_unset=True,
            exclude_none=True,
        )
        if "name" in values:
            values["name"] = str(values["name"] or "").strip()
            if not values["name"]:
                raise ValueError("报告模板名称不能为空")
        if "type" in values:
            values["type"] = str(values["type"] or "").strip().lower()
        if not values:
            raise ValueError("报告模板更新字段不能为空")
        report_service.store.update_report_template_to_dao(
            data={
                "template_id": req.template_id,
                **values,
            },
        )
        res.msg = "更新报告模板成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def delete_report_template_req(
        template_id: str | int,
) -> Result:
    res = Result()
    try:
        report_service.delete_template(
            template_id=template_id,
        )
        res.msg = "删除报告模板成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def upload_report_template_req(
        r: fa.Request,
        file: fa.UploadFile = fa.File(...),
        name: str = fa.Form(default=""),
        type: str = fa.Form(default=""),
        remark: str = fa.Form(default=""),
) -> Result:
    res = Result()
    file_path = None
    try:
        user_id = _user_id(r)
        filename = str(file.filename or "").strip()
        ext = Path(filename).suffix.lower()
        if ext != report_service.TEMPLATE_EXT:
            raise ValueError(
                f"不支持的模板格式: {ext or '无扩展名'}，"
                f"仅支持 {report_service.TEMPLATE_EXT}"
            )
        content = await file.read()
        if not content:
            raise ValueError("模板文件内容为空")
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as ex:
            raise ValueError("模板文件必须是 UTF-8 编码") from ex
        template_name = str(name or Path(filename).stem).strip()
        if not template_name:
            raise ValueError("报告模板名称不能为空")
        template_id = shared.sid.new()
        file_path = report_service.make_path(
            template_id=template_id,
        )
        report_service.save(
            file_path=file_path,
            content=content,
        )
        relative_path = report_service.relative_path(file_path)
        report_service.store.add_report_template_to_dao(
            data={
                "id": template_id,
                "name": template_name,
                "type": str(type or "").strip().lower(),
                "ext": ext.lstrip("."),
                "path": relative_path,
                "content": text,
                "remark": remark,
                "created_by": user_id,
            },
        )
        res.data = {
            "template_id": template_id,
            "path": relative_path,
            "ext": ext.lstrip("."),
            "content_length": len(text),
        }
        res.msg = "上传报告模板成功"
    except Exception as ex:
        if file_path is not None:
            Path(file_path).unlink(missing_ok=True)
        res.code = -1
        res.msg = str(ex)
    return res


def add_report_req(
        r: fa.Request,
        req: AddReportReq,
) -> Result:
    res = Result()
    try:
        user_id = _user_id(r)
        values = []
        for item in shared.util.list_(req.data):
            data = item.model_dump()
            report_id = _int_id(data.pop("report_id", 0), "report_id")
            if report_id:
                data["id"] = report_id
            data["name"] = str(data.get("name") or "").strip()
            if not data["name"]:
                raise ValueError("报告名称不能为空")
            data["type"] = str(data.get("type") or "").strip().lower()
            data["status"] = str(data.get("status") or "draft").strip().lower()
            data["template_id"] = _int_id(data.get("template_id"), "template_id")
            data["task_id"] = _int_id(data.get("task_id"), "task_id")
            data["extra"] = shared.util.dict_(data.get("extra"))
            data["created_by"] = user_id
            values.append(data)
        if not values:
            raise ValueError("报告不能为空")
        rows = report_service.store.add_report_to_dao(
            data=values,
            update=req.update,
        )
        res.data = {
            "report_ids": [row["id"] for row in rows],
        }
        res.msg = "新增报告成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def query_report_req(
        report_id: str | int | None = None,
        report_name: str = "",
        type_: str | None = fa.Query(default=None, alias="type"),
        status: str | None = None,
        user_id: str | int | None = None,
) -> Result:
    res = Result()
    try:
        list_ = report_service.store.query_report_from_dao(
            report_id=report_id,
            report_name=report_name,
            type_=type_,
            status=status,
            user_id=user_id,
        )
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def query_report_list_req(
        report_id: str | int | None = None,
        report_name: str = "",
        type_: str | None = fa.Query(default=None, alias="type"),
        status: str | None = None,
        user_id: str | int | None = None,
        page_no: int = 1,
        page_size: int = 30,
) -> Result:
    res = Result()
    try:
        total, list_ = report_service.store.query_report_list_from_dao(
            report_id=report_id,
            report_name=report_name,
            type_=type_,
            status=status,
            user_id=user_id,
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


def update_report_req(
        req: UpdateReportReq,
) -> Result:
    res = Result()
    try:
        values = req.model_dump(
            exclude={"report_id"},
            exclude_unset=True,
            exclude_none=True,
        )
        if "name" in values:
            values["name"] = str(values["name"] or "").strip()
            if not values["name"]:
                raise ValueError("报告名称不能为空")
        if "type" in values:
            values["type"] = str(values["type"] or "").strip().lower()
        if "status" in values:
            values["status"] = str(values["status"] or "").strip().lower()
        if "template_id" in values:
            values["template_id"] = _int_id(
                values["template_id"],
                "template_id",
            )
        if "task_id" in values:
            values["task_id"] = _int_id(values["task_id"], "task_id")
        if not values:
            raise ValueError("报告更新字段不能为空")
        report_service.store.update_report_to_dao(
            data={
                "report_id": req.report_id,
                **values,
            },
        )
        res.msg = "更新报告成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def delete_report_req(
        report_id: str | int,
) -> Result:
    res = Result()
    try:
        report_service.store.delete_report_from_dao(
            report_id=report_id,
        )
        res.msg = "删除报告成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def download_report_req(
        report_id: str | int,
):
    """下载报告生成任务产出的 Word 文档。"""
    try:
        rows = report_service.store.query_report_from_dao(
            report_id=report_id,
        )
        if not rows:
            raise fa.HTTPException(
                status_code=fa.status.HTTP_404_NOT_FOUND,
                detail="报告不存在",
            )
        row = rows[0]
        relative = str(row.get("report_path") or "").strip()
        if not relative:
            raise fa.HTTPException(
                status_code=fa.status.HTTP_404_NOT_FOUND,
                detail="报告尚未生成 Word 文档",
            )
        file_path = report_service.state.public_dir.parent / relative
        if not file_path.is_file():
            raise fa.HTTPException(
                status_code=fa.status.HTTP_404_NOT_FOUND,
                detail=f"报告文件不存在: {relative}",
            )
        name = str(row.get("report_name") or "报告").strip() or "报告"
        return FileResponse(
            path=file_path,
            filename=f"{name}.docx",
            media_type=(
                "application/vnd.openxmlformats-officedocument"
                ".wordprocessingml.document"
            ),
        )
    except fa.HTTPException:
        raise
    except Exception as ex:
        raise fa.HTTPException(
            status_code=fa.status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(ex),
        ) from ex


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/report",
        tags=["Report"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="/template/list",
        endpoint=query_report_template_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/template",
        endpoint=query_report_template_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/template",
        endpoint=add_report_template_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/template",
        endpoint=update_report_template_req,
        methods=["PUT"],
    )
    router.add_api_route(
        path="/template",
        endpoint=delete_report_template_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/template/upload",
        endpoint=upload_report_template_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/list",
        endpoint=query_report_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="",
        endpoint=query_report_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="",
        endpoint=add_report_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="",
        endpoint=update_report_req,
        methods=["PUT"],
    )
    router.add_api_route(
        path="",
        endpoint=delete_report_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/download",
        endpoint=download_report_req,
        methods=["GET"],
    )
    app.include_router(
        router=router,
    )
