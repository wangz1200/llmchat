from __future__ import annotations

import logging

import fastapi as fa
import httpx
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import shared
from app.api.base import Result
from app.service.vector import vector as vector_service
from app.state import state


_logger = logging.getLogger(__name__)
_MAX_ID = 2**63 - 1
_Ids = str | int | list[str | int] | None


class QueryVectorReq(BaseModel):

    text: str
    wiki_score: float = 0.2
    chunk_score: float = 0.5
    kb_id: list[str] | None = Field(
        default=None,
        description="知识库 ID，可重复传参或用英文逗号分隔，仅包含直接归属的文件",
    )
    file_id: list[str] | None = Field(
        default=None,
        description="知识库文件 ID，可重复传参或用英文逗号分隔，与 kb_id 取授权并集",
    )


def _parse_id(
        value: str,
        field: str,
) -> int:
    if (
        not isinstance(value, str) or
        not value.isascii() or
        not value.isdecimal()
    ):
        raise ValueError(f"{field} 必须是十进制正整数")
    number = int(value)
    if not 1 <= number <= _MAX_ID:
        raise ValueError(f"{field} 必须在 1 到 {_MAX_ID} 之间")
    return number


async def _query_user_kb_files(
        user_id: str | int,
        kb_id: _Ids = None,
        file_id: _Ids = None,
) -> list[int]:
    """由权限接口计算当前用户选中范围内的授权文件并集。"""
    url = state.kb_url
    if not url:
        raise RuntimeError("未配置 kb.url")
    params = {"userId": str(_parse_id(str(user_id), "userId"))}
    for name, selection in (("kb_id", kb_id), ("file_id", file_id)):
        values = shared.util.list_(selection)
        if values:
            params[name] = ",".join(
                str(_parse_id(item, name))
                for value in values
                for item in str(value).split(",")
            )
    # 显式空选择不能退化为查询全部授权文件。
    if (
        len(params) == 1 and
        (kb_id is not None or file_id is not None)
    ):
        return []
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10, connect=3),
            follow_redirects=False,
        ) as client:
            response = await client.get(
                url,
                params=params,
            )
        if response.status_code != 200:
            raise RuntimeError(f"知识库权限接口 HTTP 状态异常 {response.status_code}")
        result = response.json()
    except (httpx.HTTPError, ValueError) as ex:
        raise RuntimeError("知识库权限接口请求失败") from ex
    if not isinstance(result, dict):
        raise RuntimeError("知识库权限接口响应格式错误")
    if result.get("code") == 422:
        raise ValueError(result.get("msg") or "知识库权限接口参数错误")
    if (
        result.get("code") != 200 or
        result.get("success") is not True
    ):
        raise RuntimeError("查询知识库权限失败")
    files = result.get("data")
    if not isinstance(files, list):
        raise RuntimeError("知识库权限接口返回的文件 ID 列表格式错误")
    return [
        _parse_id(value, "授权文件 ID")
        for value in files
    ]


async def query_vector_req(
        r: fa.Request,
        req: QueryVectorReq = fa.Query(),
) -> Result:
    """在当前用户授权范围内检索。省略 kb_id 和 file_id 时检索全部授权文件。"""
    res = Result()
    try:
        # 避免把 kb_id[] 等错误参数当成未指定检索范围。身份只取认证会话。
        unknown = r.query_params.keys() - QueryVectorReq.model_fields.keys() - {"token", "userId"}
        if unknown:
            raise ValueError("查询参数无效，筛选范围请使用 kb_id 或 file_id")
        files = await _query_user_kb_files(
            user_id=r.session.get("user_id", 0),
            kb_id=req.kb_id,
            file_id=req.file_id,
        )
        if not files:
            raise PermissionError("没有可检索的授权文件")
        res.data = await run_in_threadpool(
            vector_service.query,
            text=req.text,
            wiki_score=req.wiki_score,
            chunk_score=req.chunk_score,
            files=files,
        )
    except Exception as ex:
        _logger.warning("向量检索失败，%s", ex)
        res.code = -1
        res.msg = str(ex)
    return res


def init(
        app: fa.FastAPI,
) -> None:
    router = fa.APIRouter(
        prefix="/vector",
        tags=["Vector"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="",
        endpoint=query_vector_req,
        methods=["GET"],
    )
    app.include_router(
        router=router,
    )
