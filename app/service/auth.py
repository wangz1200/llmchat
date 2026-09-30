"""认证服务。"""

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import PasswordTable, UserTable


class QueryPassword:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            user: str,
    ) -> list[dict]:
        t_user = self.state.dao.table.get(
            name=UserTable.TABLE_NAME,
        )
        t_password = self.state.dao.table.get(
            name=PasswordTable.TABLE_NAME,
        )
        stmt = self.state.dao.select(
            t_user.c.id.label("user_id"),
            t_user.c.user.label("user"),
            t_user.c.name.label("user_name"),
            sa.func.coalesce(
                t_password.c.password,
                "abc123",
            ).label("password"),
        ).select_from(
            t_user.join(
                t_password,
                t_password.c.user_id == t_user.c.id,
            )
        )
        conditions = []
        if user:
            conditions.append(t_user.c.user == user)
        if not conditions:
            raise ValueError("查询密码参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin() as tx:
            return self.state.dao.list_(
                rows=tx.execute(stmt),
            )


class AuthService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.query_password: QueryPassword | None = None
        if state is not None:
            self.init(state=state)

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_password = QueryPassword(
            state=self.state,
        )

    def login(
            self,
            user: str,
            password: str,
    ):
        info = self.query_password(
            user=user,
        )
        if not info:
            raise ValueError("当前用户不存在")
        item = info[0]
        if item["password"] != password:
            raise ValueError("密码错误")
        token = shared.auth.new(
            user_id=item["user_id"],
            user=item["user"],
        )
        return {
            "token": token,
            "user_id": item["user_id"],
            "user": item["user"],
            "user_name": item["user_name"],
        }


auth = AuthService()


__all__ = (
    "AuthService",
    "Login",
    "QueryPassword",
    "auth",
)
