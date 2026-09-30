"""认证接口。

提供登录、登出路由，Token 由 ``app.shared.auth`` 签发和校验。
"""

from __future__ import annotations

import fastapi as fa
from pydantic import BaseModel

from app import shared
from app.api.base import Result
from app.service.auth import (
    auth as auth_service,
)


class LoginReq(BaseModel):
    """登录请求"""
    user: str
    password: str


class LoginResp(BaseModel):
    """登录响应数据"""
    token: str
    user_id: int
    user: str
    user_name: str


class RefreshReq(BaseModel):
    """刷新 Token 请求"""
    token: str


class ChangePasswordReq(BaseModel):
    """修改密码请求"""
    old_password: str
    new_password: str


class UserInfoResp(BaseModel):
    """用户信息响应"""
    user_id: int
    user: str
    user_name: str


async def login_req(
    r: fa.Request,
    req: LoginReq,
) -> Result:
    """用户登录

    验证用户名密码，返回 JWT token
    """
    res = Result()
    try:
        token = r.headers.get("authorization", None)
        if token:
            # 处理 "Bearer <token>" 格式，提取纯 token
            token = token.split(" ")[-1]
            if not shared.auth.parse(token):
                raise Exception("登录失败")
            else:
                res.data = {
                    "token": token,
                }
        else:
            data = auth_service.login(
                user=req.user,
                password=req.password,
            )
            res.data = data
        res.msg = "登录成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


async def logout_req(
    r: fa.Request,
) -> Result:
    """用户登出

    客户端应删除本地保存的 token
    服务端仅返回成功状态
    """
    res = Result()
    res.msg = "登出成功"
    return res


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/auth",
        tags=["Auth"],
        # dependencies=[fa.Depends(shared.auth.request)],
    )
    router.add_api_route(
        path="/login",
        endpoint=login_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="/logout",
        endpoint=logout_req,
        methods=["POST"],
    )
    app.include_router(
        router=router,
    )
