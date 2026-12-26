from __future__ import annotations

import json

import fastapi as fa
from anyio import CancelScope
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sse_starlette import EventSourceResponse
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from app import shared
from app.api.base import Result
from app.service.chat import chat as chat_service
from app.service.user import user as user_service


STREAM_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, proxy-revalidate, max-age=0, s-maxage=0",
    "Pragma": "no-cache",
    "Expires": "0",
    "Surrogate-Control": "no-store",
    "X-Accel-Buffering": "no",
}


class _ChatResponse(EventSourceResponse):

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # 发送片段时断连，生成器仍停在 yield，需要显式关闭以保存已生成的回答。
            with CancelScope(shield=True):
                await self.body_iterator.aclose()


class ChatReq(BaseModel):

    content: str
    model: str
    messages: dict | list[dict] | None = None
    session_id: str | int = 0
    max_tokens: int = Field(default=16 * 1024, ge=0)
    recursion_limit: int = Field(default=32, ge=1)
    thinking: bool = False
    kb: str | StrictInt | list[str | StrictInt] | StrictBool | None = Field(
        default=True,
        description="true 查询全部授权知识库，指定知识库 ID 或 ID 列表可限定范围，false 关闭知识库检索",
    )
    db: str | int | list[str | int] | bool | None = None
    embedding_score: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="向量检索的最低相似度，默认不设阈值。",
    )
    top_n: int = Field(
        default=20,
        ge=1,
        le=16_384,
        description="每组关键词在精排前最多召回的向量条数。",
    )
    rerank_score: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="父片段最低精排分数，默认 0.8，等于阈值时保留。",
    )


def _user_id(
        r: fa.Request,
) -> str | int:
    user_id = r.session.get("user_id") or 0
    if not user_id:
        raise fa.HTTPException(
            status_code=fa.status.HTTP_401_UNAUTHORIZED,
            detail="用户未登录",
        )
    return user_id


def _normalize_session_id(
        value: str | int | None,
) -> str | int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    value = str(value).strip()
    if not value:
        return None
    if value.isdigit():
        return int(value)
    return None


def _latest_user_content(
        message: dict | list[dict] | None,
) -> str:
    items = message if isinstance(message, list) else [message]
    for item in reversed(items):
        item = shared.util.dict_(item)
        if item.get("role") != "user":
            continue
        content = item.get("content", "")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


async def delete_session_req(
        r: fa.Request,
        session_id: str | int,
        with_log: bool = True,
) -> Result:
    result = Result()
    try:
        id_ = _user_id(r)
        current_id = _normalize_session_id(session_id)
        if not isinstance(current_id, int) or current_id <= 0:
            raise ValueError("会话ID格式错误")
        chat_service.store.delete_chat_session_from_dao(
            session_id=current_id,
            user_id=id_,
            with_log=with_log,
        )
    except Exception as ex:
        result.code = -1
        result.msg = str(ex)
    return result


async def get_chat_session_id_req(
        r: fa.Request,
) -> Result:
    _user_id(r)
    result = Result()
    result.data = {
        "sid": shared.sid.new(),
    }
    return result


async def get_chat_session_list_req(
        r: fa.Request,
        page_no: int = 1,
        page_size: int = 30,
) -> Result:
    result = Result()
    try:
        user_id = _user_id(r)
        total, list_ = chat_service.store.query_chat_session_list_from_dao(
            user_id=user_id,
            page_no=page_no,
            page_size=page_size,
        )
        result.data = {
            "total": total,
            "list": list_
        }
    except Exception as ex:
        result.code = -1
        result.msg = str(ex)
    return result


def _attach_kb_events(
        logs: list[dict],
) -> None:
    """按本轮用户消息关联工具状态和引用，避免重复存储父片段正文。"""
    answers = {}
    calls = {}
    references = {}
    for row in logs:
        extra = row.get("extra") or {}
        if (
            not isinstance(extra, dict) or
            extra.get("engine") != "kb" or
            not extra.get("user_log_id")
        ):
            continue
        key = (row["session_id"], str(extra["user_log_id"]))
        match row["role"]:
            case "assistant":
                answers[key] = extra
            case "tool" if extra.get("tool_call_id"):
                calls.setdefault(key, {})[extra["tool_call_id"]] = extra
            case "reference":
                try:
                    references[key] = json.loads(row["content"])
                except json.JSONDecodeError:
                    continue
    for key, extra in answers.items():
        if key in calls:
            extra["tools"] = {"calls": list(calls[key].values())}
        if key in references:
            extra["references"] = references[key]


async def get_chat_log_req(
        r: fa.Request,
        log_id: str | int | list[str | int] | None = fa.Query(default=None),
        session_id: str | int | list[str | int] | None = fa.Query(default=None),
):
    res = Result()
    try:
        user_id = _user_id(r)
        list_ = chat_service.store.query_chat_log_from_dao(
            log_id=log_id,
            session_id=session_id,
            user_id=user_id,
        )
        _attach_kb_events(list_)
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res

async def get_chat_log_list_req(
        r: fa.Request,
        session_id: str | int,
) -> Result:
    result = Result()
    try:
        user_id = _user_id(r)
        if not user_id:
            raise Exception("用户ID不能为空")
        total, list_ = chat_service.store.query_chat_log_list_from_dao(
            session_id=session_id,
            user_id=_user_id(r),
            page_no=1,
            page_size=1000,
        )
        _attach_kb_events(list_)
        result.data = {
            "total": total,
            "list": list_,
        }
    except Exception as ex:
        result.code = -1
        result.msg = str(ex)
    return result


async def chat_req(
        r: fa.Request,
        req: ChatReq,
) -> EventSourceResponse:
    content = req.content.strip() or _latest_user_content(req.messages)
    if not content:
        raise fa.HTTPException(
            status_code=fa.status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="问答内容不能为空",
        )
    user_id = _user_id(r)
    if req.db and not req.kb:
        users = await run_in_threadpool(
            user_service.store.query_user_from_dao,
            user_id=user_id,
        )
        if not any(row["user_type"] == "admin" for row in users):
            raise fa.HTTPException(
                status_code=fa.status.HTTP_403_FORBIDDEN,
                detail="数据问答仅对管理员开放",
            )
    session_id = _normalize_session_id(req.session_id) or shared.sid.new()
    return _ChatResponse(
        chat_service.chat(
            content=content,
            session_id=session_id,
            user_id=user_id,
            model=req.model,
            max_tokens=req.max_tokens,
            recursion_limit=req.recursion_limit,
            thinking=req.thinking,
            kb=req.kb,
            db=req.db,
            embedding_score=req.embedding_score,
            top_n=req.top_n,
            rerank_score=req.rerank_score,
        ),
        headers=STREAM_HEADERS,
    )


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/chat",
        tags=["Chat"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="/session",
        endpoint=delete_session_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/session/id",
        endpoint=get_chat_session_id_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/session/list",
        endpoint=get_chat_session_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/log",
        endpoint=get_chat_log_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/log/list",
        endpoint=get_chat_log_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/chat",
        endpoint=chat_req,
        methods=["POST"],
    )
    app.include_router(
        router=router,
    )
