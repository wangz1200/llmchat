"""用户接口。

提供用户查询、创建、更新、删除和密码修改路由。
"""

from __future__ import annotations

import fastapi as fa
from pydantic import BaseModel

from app import shared
from app.api.base import Result
from app.service.user import (
    user as user_service,
)


class QueryUserReq(BaseModel):
    """用户查询请求"""
    user_id: str | int = 0
    user: str = ""
    name: str = ""


class AddUserReq(BaseModel):
    """创建用户请求"""
    id: str | int = 0
    user: str
    name: str = ""
    password: str = ""
    remark: str = ""


class UpdateUserReq(BaseModel):
    """更新用户请求"""
    user_id: str | int
    user: str = ""
    name: str = ""
    password: str = ""
    remark: str = ""


class DeleteUserReq(BaseModel):
    """删除用户请求"""
    user_id: str | int


class UserInfo(BaseModel):
    """用户信息"""
    user_id: int
    user: str
    user_name: str
    remark: str = ""
    created_by: int = 0
    created_at: int = 0


class UserListResp(BaseModel):
    """用户列表响应"""
    total: int
    list: list[dict]


async def get_user_req(
    r: fa.Request,
    user_id: str | int
):
    res = Result()
    try:
        list_ = user_service.store.query_user_from_dao(
            user_id=user_id,
        )
        res.data = {
            "list": list_,
        }
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def add_user_req(
    r: fa.Request,
    req: AddUserReq,
) -> Result:
    """创建用户"""
    res = Result()
    try:
        operator_id = r.session.get("user_id", 0)

        data = {
            "id": req.id if req.id else shared.sid.new(),
            "user": req.user,
            "name": req.name or req.user,
            "password": req.password,
            "remark": req.remark,
            "created_by": operator_id,
            "created_at": shared.util.date.now(),
        }

        users = user_service.store.add_user_to_dao(data=data)
        res.data = {"user_id": users[0]["id"]}
        res.msg = "创建用户成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def update_user_req(
    r: fa.Request,
    req: UpdateUserReq,
) -> Result:
    """更新用户"""
    res = Result()
    try:
        if not req.user_id:
            raise Exception("user_id 不能为空")

        data = {
            "user_id": req.user_id,
        }
        if req.user:
            data["user"] = req.user
        if req.name:
            data["name"] = req.name
        if req.password:
            data["password"] = req.password
        if "remark" in req.model_fields_set:
            data["remark"] = req.remark

        user_service.store.update_user_to_dao(data=data)
        res.msg = "更新用户成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def delete_user_req(
    r: fa.Request,
    req: DeleteUserReq,
) -> Result:
    """删除用户"""
    res = Result()
    try:
        if not req.user_id:
            raise Exception("user_id 不能为空")

        # 不能删除自己
        operator_id = r.session.get("user_id", 0)
        if int(operator_id) == int(req.user_id):
            raise Exception("不能删除当前登录用户")

        user_service.store.delete_user_from_dao(user_id=req.user_id)
        res.msg = "删除用户成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def query_user_list_req(
    keyword: str = "",
    page_no: int = 1,
    page_size: int = 30,
) -> Result:
    """查询用户列表"""
    res = Result()
    try:
        total, list_ = user_service.store.query_user_list_from_dao(
            keyword=keyword,
            page_no=page_no,
            page_size=page_size,
        )
        res.data = {"total": total, "list": list_}
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def get_user_info_req(
    r: fa.Request,
) -> Result:
    """获取当前用户信息"""
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise Exception("用户未登录")

        users = user_service.store.query_user_from_dao(
            user_id=user_id,
        )
        if not users:
            raise Exception("用户不存在")

        res.data = users[0]
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def update_password_req(
    r: fa.Request,
    old_password: str = fa.Query(...),
    new_password: str = fa.Query(...),
) -> Result:
    """修改密码"""
    res = Result()
    try:
        user_id = r.session.get("user_id", 0)
        if not user_id:
            raise Exception("用户未登录")

        user_service.update_user_password(
            user_id=user_id,
            old_password=old_password,
            new_password=new_password,
        )
        res.msg = "密码修改成功"
    except Exception as ex:
        res.code = -1
        res.msg = str(ex)
    return res


def init(
        app: fa.FastAPI
) -> None:
    router = fa.APIRouter(
        prefix="/user",
        tags=["User"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="",
        endpoint=get_user_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="",
        endpoint=add_user_req,
        methods=["POST"],
    )
    router.add_api_route(
        path="",
        endpoint=update_user_req,
        methods=["PUT"],
    )
    router.add_api_route(
        path="",
        endpoint=delete_user_req,
        methods=["DELETE"],
    )
    router.add_api_route(
        path="/list",
        endpoint=query_user_list_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/info",
        endpoint=get_user_info_req,
        methods=["GET"],
    )
    router.add_api_route(
        path="/password",
        endpoint=update_password_req,
        methods=["PUT"],
    )
    app.include_router(
        router=router,
    )
