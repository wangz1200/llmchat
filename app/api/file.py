from __future__ import annotations

import shutil
import threading
import mimetypes
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import fastapi as fa
import httpx
from pydantic import AliasChoices, BaseModel, Field
from starlette.responses import FileResponse

from app import shared
from app.api.base import Result
from app.service.file import (
    file as file_service,
)
from app.agent.file import SyncFileAgent


class ParseFileItem(BaseModel):

    file_id: str | int
    file_url: str
    vlm: str = "vlm"


class SyncFileChunkReq(BaseModel):

    source: Literal["dao", "file"]
    file_id: str | int | list[str | int]
    collection: str = "default"
    vlm: str = "vlm"
    rebuild: bool = True


class ParseFileReq(BaseModel):

    data: ParseFileItem | list[ParseFileItem]

    def data_(self):
        ret = []
        data = shared.util.list_(self.data)
        for d in data:
            ret.append(d.model_dump())
        return ret


class FileUploadReq(BaseModel):

    id: str | int = 0
    name: str = ""
    type: str = ""
    url: str = ""
    remark: str = ""


class FileUpdateReq(BaseModel):

    file_id: str | int
    name: str | None = None
    type: str | None = None
    remark: str | None = None


class FileSyncItem(BaseModel):

    file_id: str | int


class FileSyncReq(BaseModel):

    data: FileSyncItem | list[FileSyncItem]
    chunk_size: int = 3000
    vector: str = "kb"
    llm: str = Field(default="llm", validation_alias=AliasChoices("llm", "image_llm"))
    vlm: str = ""
    type_: str | list[str] | None = None
    rebuild: bool = True

    def data_(self, user_id: str | int = 0):
        return [
            {
                **item.model_dump(),
                "user_id": user_id,
            }
            for item in shared.util.list_(self.data)
        ]


class FileChunkSyncReq(BaseModel):

    file_id: str | int
    chunk_size: int = 3000
    vlm: str = "vlm"
    collection: str = "default"


class FileChunkVectorSyncReq(BaseModel):

    file_id: str | int
    collection: str = "default"


class FileCmdReq(BaseModel):

    cmd: str
    args: dict[str, Any] | None = None


async def query_file_req(
        r: fa.Request,
        file_id: str | int | list[str | int] | None = None,
        file_name: str = "",
):
    res = Result()
    try:
        data = file_service.store.query_file_from_dao(
            file_id=file_id,
            file_name=file_name,
        )
        res.data = data
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res
    

async def query_file_list_req(
    file_name: str = "",
    file_ext: str = "",
    page_no: int = 1,
    page_size: int = 30,
) -> Result:
    res = Result()
    try:
        total, list_ = file_service.store.query_file_list_from_dao(
            file_name=file_name,
            file_ext=file_ext,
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


async def add_file_req(
        r: fa.Request,
        file: fa.UploadFile = fa.File(...),
        id: str = fa.Form(default=""),
        name: str = fa.Form(default=""),
        type: str = fa.Form(default=""),
        url: str = fa.Form(default=""),
        remark: str = fa.Form(default=""),
        vector: str = fa.Form(default="kb"),
) -> Result:
    res = Result()
    file_path = None
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise ValueError("用户ID不能为空")
        file_id = str(id or "").strip()
        if file_id and not file_id.isdigit():
            raise ValueError("文件ID格式错误")
        file_id = int(file_id or 0) or shared.sid.new()
        name = (name or file.filename or "").strip()
        ext = Path(file.filename or "").suffix
        if ext.lower() == ".csv":
            raise ValueError("暂不支持 CSV 文件")
        content = await file.read()
        if not content:
            raise ValueError("文件内容为空")
        file_md5 = shared.util.md5(content)
        if file_service.store.query_file_from_dao(
            md5=file_md5
        ):
            raise ValueError("文件已存在，请勿重复上传")
        file_path = file_service.make_path(
            file_id=file_id,
            ext=ext,
        )
        file_service.save(
            file_path=file_path,
            content=content,
        )
        record = {
            "id": file_id,
            "name": name,
            "ext": ext,
            "type": type,
            "md5": file_md5,
            "url": url,
            "remark": remark,
            "text": name,
            "created_by": user_id,
            "created_at": shared.util.date.now(),
        }
        file_service.store.add_file_to_dao(
            data=record,
        )
        file_service.store.add_file_to_vector(
            data=record,
            vector=vector,
        )
        res.data = {
            "file_id": file_id,
        }
        res.msg = "新增文件成功"
    except Exception as ex:
        if file_path is not None:
            shutil.rmtree(file_path.parent, ignore_errors=True)
        res.code = -1
        res.msg = str(ex)
    return res


def update_file_req(
        r: fa.Request,
        req: FileUpdateReq,
) -> Result:
    res = Result()
    try:
        values = req.model_dump(
            exclude={"file_id"},
            exclude_none=True,
        )
        if "name" in values:
            values["name"] = values["name"].strip()
            if not values["name"]:
                raise ValueError("文件名称不能为空")
        file_service.store.update_file_to_dao(
            data={
                "file_id": req.file_id,
                **values,
            },
        )
        res.msg = "更新文件成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def delete_file_req(
    r: fa.Request,
    file_id: str | int,
    collection: str = "kb",
) -> Result:
    res = Result()
    try:
        file_service.delete_file(
            file_id=file_id,
            vector=collection,
        )
        res.msg = "删除文件成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def sync_file_req(
        r: fa.Request,
        req: FileSyncReq,
):
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise ValueError("用户ID不能为空")
        file_ids = [
            item["file_id"]
            for item in req.data_(user_id=user_id)
        ]
        if not file_ids:
            raise ValueError("文件不能为空")
        agent = SyncFileAgent(
            state=file_service.state,
            file_id=file_ids,
            rebuild=req.rebuild,
            chunk_size=req.chunk_size,
            vector=req.vector,
            model=req.llm,
            vlm=req.vlm,
            type_=req.type_,
        )
        result = agent.run()
        res.data = result
        res.msg = "文件同步成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def get_sync_options_req() -> Result:
    res = Result()
    try:
        config = file_service.state.config
        llm_models = []
        vlm_models = []
        for name, model in config.lm.items():
            item = {
                "name": name,
                "model": model.model,
                "provider": model.provider,
            }
            if model.type == "llm":
                llm_models.append(item)
            elif model.type == "vlm":
                vlm_models.append(item)
        res.data = {
            "llm_models": llm_models,
            "vlm_models": vlm_models,
            "vector": "kb",
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def parse_file_req(
        r: fa.Request,
        req: ParseFileReq,
):
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise ValueError("用户ID不能为空")
        results = []
        async with httpx.AsyncClient(
                follow_redirects=True,
                timeout=120,
        ) as client:
            for item in req.data_():
                file_id = int(item["file_id"])
                if file_id <= 0:
                    raise ValueError("文件ID必须大于 0")
                file_url = str(item["file_url"] or "").strip()
                parsed_url = urlsplit(file_url)
                if parsed_url.scheme.lower() not in {"http", "https"} or not parsed_url.netloc:
                    raise ValueError(f"文件 URL 无效: {file_url}")
                ext = Path(unquote(parsed_url.path)).suffix
                if not ext:
                    raise ValueError(f"无法从文件 URL 获取扩展名: {file_url}")
                response = await client.get(file_url)
                response.raise_for_status()
                if not response.content:
                    raise ValueError(f"文件内容为空: {file_url}")
                file_path = file_service.make_path(
                    file_id=file_id,
                    ext=ext,
                )
                file_service.save(
                    file_path=file_path,
                    content=response.content,
                )
                html_path = SyncFileAgent(
                    state=file_service.state,
                    vlm=item["vlm"],
                ).parse_file(
                    file_path=file_path,
                    rebuild=True,
                )
                results.append({
                    "file_id": file_id,
                    "html_path": str(html_path),
                })
        res.data = results
        res.msg = "文档解析成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def download_file_req(
        file_id: str | int,
):
    try:
        file_info = file_service.store.query_file_from_dao(
            file_id=file_id,
        )
        if not file_info:
            raise fa.HTTPException(status_code=404, detail="文件不存在")
        info = file_info[0]
        current_id = int(info["file_id"])
        ext = str(info.get("file_ext") or "").strip()
        if ext and not ext.startswith("."):
            ext = f".{ext}"
        file_path = Path(
            file_service.state.file_dir,
            str(current_id),
            f"{current_id}{ext}",
        )
        if not file_path.is_file():
            raise fa.HTTPException(status_code=404, detail="文件不存在")
        name = str(info.get("file_name") or "").strip() or file_path.name
        if ext and not name.lower().endswith(ext.lower()):
            name = f"{name}{ext}"
        return FileResponse(
            path=file_path,
            filename=name,
            media_type="application/octet-stream",
        )
    except fa.HTTPException:
        raise
    except Exception as ex:
        raise fa.HTTPException(status_code=500, detail=str(ex)) from ex


def get_file_chunk(
        r: fa.Request,
        file_id: list[str | int] = fa.Query(...),
):
    res = Result()
    try:
        list_ = file_service.store.query_file_chunk_from_dao(
            file_id=file_id,
            type_="file.text",
            parent=True,
        )
        res.data = {
            "list": list_
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def get_file_table_req(
        file_id: str | int,
        name: str,
):
    try:
        current_id = int(file_id)
    except (TypeError, ValueError) as ex:
        raise fa.HTTPException(status_code=400, detail="文件ID格式错误") from ex
    if not name or name in {".", ".."} or Path(name).name != name:
        raise fa.HTTPException(status_code=400, detail="文件名不合法")
    table_path = Path(
        file_service.state.file_dir,
        str(current_id),
        "table",
        name,
    )
    if not table_path.is_file():
        raise fa.HTTPException(status_code=404, detail="表格文件不存在")
    return FileResponse(
        path=table_path,
        media_type="text/html; charset=utf-8",
    )


def get_file_media_req(
        file_id: str | int,
        name: str,
):
    try:
        current_id = int(file_id)
    except (TypeError, ValueError) as ex:
        raise fa.HTTPException(status_code=400, detail="文件ID格式错误") from ex
    if not name or name in {".", ".."} or Path(name).name != name:
        raise fa.HTTPException(status_code=400, detail="文件名不合法")
    media_path = Path(
        file_service.state.file_dir,
        str(current_id),
        "media",
        name,
    )
    if not media_path.is_file():
        raise fa.HTTPException(status_code=404, detail="媒体文件不存在")
    media_type = mimetypes.guess_type(media_path.name)[0]
    return FileResponse(
        path=media_path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=3600"},
    )


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/file",
        tags=["File"],
        dependencies=[fa.Depends(shared.auth.request)],
    )
    router_no_auth = fa.APIRouter(
        prefix="/file",
    )
    router.add_api_route(
        path="/list",
        endpoint=query_file_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="",
        endpoint=update_file_req,
        methods=["PUT"],
    )
    router.add_api_route(
        path="",
        endpoint=add_file_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="",
        endpoint=delete_file_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/chunk",
        endpoint=get_file_chunk,
        methods=["GET"],
    )
    router.add_api_route(
        path="/parse",
        endpoint=parse_file_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/sync",
        endpoint=sync_file_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/sync/options",
        endpoint=get_sync_options_req,
        methods=["GET"],
    )
    router_no_auth.add_api_route(
        path="/download",
        endpoint=download_file_req,
        methods=["GET"],
    )
    router_no_auth.add_api_route(
        path="/{file_id}/table/{name}",
        endpoint=get_file_table_req,
        methods=["GET"],
    )
    router_no_auth.add_api_route(
        path="/{file_id}/media/{name}",
        endpoint=get_file_media_req,
        methods=["GET"],
    )
    app.include_router(
        router=router,
    )
    app.include_router(
        router=router_no_auth,
    )
