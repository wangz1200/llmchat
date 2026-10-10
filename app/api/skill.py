"""Skill 接口。

提供基于 Skill 的 SSE 调用入口。
"""

from __future__ import annotations

import fastapi as fa
from pydantic import BaseModel, Field
from sse_starlette import EventSourceResponse

from app import shared
from app.service.skill import (
    skill as skill_service,
)


class SkillReq(BaseModel):

    skill: str = Field(min_length=1, description="Skill 名称")
    content: str = Field(min_length=1, description="用户输入")
    model: str = Field(default="llm", description="模型名称")
    max_tokens: int = Field(default=0, ge=0)
    recursion_limit: int = Field(default=25, ge=1)
    thinking: bool = True


def _request_authorization(
        r: fa.Request,
) -> str:
    authorization = str(r.headers.get("authorization") or "").strip()
    if authorization:
        return authorization
    token = str(r.query_params.get("token") or "").strip()
    return f"Bearer {token}" if token else ""


async def call_skill_req(
        r: fa.Request,
        req: SkillReq,
):
    return EventSourceResponse(
        skill_service.chat(
            skill=req.skill,
            content=req.content,
            authorization=_request_authorization(r),
            model=req.model,
            max_tokens=req.max_tokens,
            recursion_limit=req.recursion_limit,
            thinking=req.thinking,
        ),
    )


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/skill",
        tags=["Skill"],
        dependencies=[fa.Depends(shared.auth.request)],
    )
    router.add_api_route(
        path="",
        endpoint=call_skill_req,
        methods=["POST"],
    )
    app.include_router(
        router=router,
    )
