from __future__ import annotations

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import PasswordTable, UserTable


class QueryUserFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            user_id: str | int | list[str | int] | None = None,
            user: str = "",
            user_name: str = "",
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        if not user_id and not user and not user_name:
            raise ValueError("查询用户参数不能为空")

        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_user.c.id.label("user_id"),
            t_user.c.user.label("user"),
            t_user.c.name.label("user_name"),
            t_user.c.type.label("user_type"),
            t_user.c.extra.label("user_extra"),
            t_user.c.remark.label("user_remark"),
            t_user.c.created_by.label("created_by"),
            t_user.c.created_at.label("datetime"),
        )
        conditions = []
        if user_id:
            conditions.append(
                t_user.c.id.in_(shared.util.list_(user_id)),
            )
        if user:
            conditions.append(
                t_user.c.user == user,
            )
        if user_name:
            conditions.append(
                t_user.c.name == user_name,
            )
        if not conditions:
            raise Exception("查询参数不能为空。")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(tx=tx) as tx_:
            return self.state.dao.list_(
                rows=tx_.execute(stmt),
            )


class QueryUserListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            user: str = "",
            user_id: str | int | list[str | int] | None = None,
            user_name: str = "",
            keyword: str = "",
            tx: sa.Connection | None = None,
            page_no: int = 1,
            page_size: int = 30,
    ) -> tuple[int, list[dict]]:
        page_no = max(1, int(page_no or 1))
        page_size = max(1, int(page_size or 30))

        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_user.c.id.label("user_id"),
            t_user.c.user.label("user"),
            t_user.c.name.label("user_name"),
            t_user.c.type.label("user_type"),
            t_user.c.extra.label("user_extra"),
            t_user.c.remark.label("user_remark"),
            t_user.c.created_by.label("created_by"),
            t_user.c.created_at.label("datetime"),
        )
        conditions = []
        if user_id:
            conditions.append(
                t_user.c.id.in_(shared.util.list_(user_id)),
            )
        if user:
            conditions.append(
                t_user.c.user.like(f"%{user.strip()}%"),
            )
        if user_name:
            conditions.append(
                t_user.c.name.like(f"%{user_name.strip()}%"),
            )
        if keyword := keyword.strip():
            conditions.append(
                sa.or_(
                    t_user.c.user.like(f"%{keyword}%"),
                    t_user.c.name.like(f"%{keyword}%"),
                    t_user.c.remark.like(f"%{keyword}%"),
                )
            )
        stmt = stmt.where(*conditions)

        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_user.c.created_at.desc(),
            t_user.c.id.desc(),
        ).offset(
            (page_no - 1) * page_size,
        ).limit(
            page_size,
        )
        with self.state.dao.begin(tx=tx) as tx_:
            total = tx_.execute(total_stmt).scalar() or 0
            rows = tx_.execute(stmt)
            return total, self.state.dao.list_(rows=rows)


class AddUserToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        items = shared.util.list_(data)
        if not items:
            raise ValueError("用户数据不能为空")

        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        t_password = self.state.dao.table.get(PasswordTable.TABLE_NAME)
        columns = set(t_user.c.keys())
        created_at = shared.util.date.now()
        values = []
        passwords = []
        for item in items:
            if not isinstance(item, dict):
                raise TypeError("用户数据必须是字典")
            source = dict(item)
            username = str(source.get("user") or "").strip()
            if not username:
                raise ValueError("用户名不能为空")

            value = {
                key: field_value
                for key, field_value in source.items()
                if key in columns
            }
            value["id"] = (
                value.get("id")
                or source.get("user_id")
                or shared.sid.new()
            )
            value["user"] = username
            value["name"] = str(value.get("name") or username).strip()
            value["type"] = value.get("type") or ""
            value["extra"] = value.get("extra") or {}
            value["remark"] = value.get("remark") or ""
            value["created_by"] = value.get("created_by") or 0
            value["created_at"] = value.get("created_at") or created_at
            values.append(value)

            if "password" in source and source["password"] is not None:
                passwords.append({
                    "user_id": value["id"],
                    "password": str(source["password"]),
                })

        ids = [str(value["id"]) for value in values]
        usernames = [value["user"] for value in values]
        if len(set(ids)) != len(ids):
            raise ValueError("用户ID不能重复")
        if len(set(usernames)) != len(usernames):
            raise ValueError("用户名不能重复")

        with self.state.dao.begin(tx=tx) as tx_:
            existing_rows = self.state.dao.list_(
                rows=tx_.execute(
                    self.state.dao.select(
                        t_user.c.id,
                        t_user.c.user,
                    ).where(
                        sa.or_(
                            t_user.c.id.in_([value["id"] for value in values]),
                            t_user.c.user.in_(usernames),
                        )
                    )
                )
            )
            existing_ids = {
                str(row["id"])
                for row in existing_rows
            }
            username_owners = {
                row["user"]: str(row["id"])
                for row in existing_rows
            }
            for value in values:
                user_id = str(value["id"])
                owner_id = username_owners.get(value["user"])
                if owner_id is not None and owner_id != user_id:
                    raise ValueError(f"用户名已存在: {value['user']}")
                if user_id in existing_ids and update is not True:
                    raise ValueError(f"用户ID已存在: {value['id']}")

            stmt = self.state.dao.insert(
                t_user,
                update=update,
            )
            for index in range(0, len(values), 500):
                tx_.execute(
                    stmt.values(values[index:index + 500]),
                )

            for password in passwords:
                result = tx_.execute(
                    self.state.dao.update(
                        t_password,
                    ).where(
                        t_password.c.user_id == password["user_id"],
                    ).values(
                        password=password["password"],
                    )
                )
                if not result.rowcount:
                    tx_.execute(
                        self.state.dao.insert(t_password).values(password),
                    )
        return values


class UpdateUserToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            tx: sa.Connection | None = None,
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("用户数据不能为空")
        t_user = self.state.dao.table.get(
            name=UserTable.TABLE_NAME
        )
        t_password = self.state.dao.table.get(
            name=PasswordTable.TABLE_NAME
        )
        fields = set(t_user.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        usernames = []
        for item in data:
            id_ = item.get("id") or item.get("user_id")
            if not id_:
                raise ValueError("user_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if "user_name" in item and "name" not in value:
                value["name"] = item["user_name"]
            if "user" in value:
                value["user"] = str(value["user"] or "").strip()
                if not value["user"]:
                    raise ValueError("用户名不能为空")
                usernames.append(value["user"])
            password_supplied = (
                "password" in item
                and item["password"] is not None
            )
            if not value and not password_supplied:
                raise ValueError("用户更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
                "password_supplied": password_supplied,
                "password": str(item.get("password") or ""),
            })
        stmt = self.state.dao.update(t_user)
        stmt_password = self.state.dao.update(t_password)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            if usernames:
                username_owners = {
                    row["user"]: str(row["id"])
                    for row in self.state.dao.list_(
                        rows=tx_.execute(
                            self.state.dao.select(
                                t_user.c.id,
                                t_user.c.user,
                            ).where(
                                t_user.c.user.in_(usernames),
                            )
                        )
                    )
                }
                for v_ in updates:
                    username = v_["value"].get("user")
                    owner_id = username_owners.get(username)
                    if (
                        username
                        and owner_id is not None
                        and owner_id != str(v_["id"])
                    ):
                        raise ValueError(f"用户名已存在: {username}")
            for v_ in updates:
                if v_["value"]:
                    tx_.execute(
                        stmt.where(
                            t_user.c.id == v_["id"],
                        ).values(
                            **v_["value"],
                        )
                    )
                if v_["password_supplied"]:
                    result = tx_.execute(
                        stmt_password.where(
                            t_password.c.user_id == v_["id"],
                        ).values(
                            password=v_["password"],
                        )
                    )
                    if not result.rowcount:
                        tx_.execute(
                            self.state.dao.insert(t_password).values({
                                "user_id": v_["id"],
                                "password": v_["password"],
                            }),
                        )


class DeleteUserFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            user_id: str | int | list[str | int],
            tx: sa.Connection | None = None,
    ) -> None:
        user_ids = shared.util.list_(user_id)
        if not user_ids:
            raise ValueError("user_id 不能为空")

        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        t_password = self.state.dao.table.get(PasswordTable.TABLE_NAME)
        with self.state.dao.begin(tx=tx) as tx_:
            tx_.execute(
                self.state.dao.delete(t_password).where(
                    t_password.c.user_id.in_(user_ids),
                )
            )
            tx_.execute(
                self.state.dao.delete(t_user).where(
                    t_user.c.id.in_(user_ids),
                )
            )


class QueryUserPasswordFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            user: str = "",
            user_id: str | int = 0,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        if not user and not user_id:
            raise ValueError("查询用户密码参数不能为空")

        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        t_password = self.state.dao.table.get(PasswordTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_user.c.id.label("user_id"),
            t_user.c.user.label("user"),
            t_user.c.name.label("user_name"),
            t_password.c.password.label("password"),
        ).select_from(
            t_user.join(
                t_password,
                t_password.c.user_id == t_user.c.id,
            )
        )
        conditions = []
        if user:
            conditions.append(
                t_user.c.user == user,
            )
        if user_id:
            conditions.append(
                t_user.c.id == user_id,
            )
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(tx=tx) as tx_:
            return self.state.dao.list_(
                rows=tx_.execute(stmt),
            )


class AddUserPasswordToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ):
        data = shared.util.list_(data)
        if not data:
            raise Exception("数据不能为空")
        t_password = self.state.dao.table.get(
            name=PasswordTable.TABLE_NAME
        )
        stmt = self.state.dao.insert(
            t_password, update=update
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for i in range(0, len(data), 500):
                tx_.execute(
                    stmt.values(data[i:i + 500]),
                )


class LoginUser:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_user_password_from_dao = QueryUserPasswordFromDao(
            state=self.state,
        )

    def __call__(
            self,
            user: str,
            password: str,
            tx: sa.Connection | None = None,
    ) -> dict:
        user = str(user or "").strip()
        if not user:
            raise ValueError("用户名不能为空")

        users = self.query_user_password_from_dao(
            user=user,
            tx=tx,
        )
        if not users:
            raise Exception("当前用户不存在")

        user_info = users[0]
        if user_info["password"] != password:
            raise Exception("密码错误")

        token = shared.auth.new(
            user_id=user_info["user_id"],
            user=user_info["user"],
        )
        return {
            "token": token,
            "user_id": user_info["user_id"],
            "user": user_info["user"],
            "user_name": user_info["user_name"],
        }


class UpdateUserPassword:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_user_password_from_dao = QueryUserPasswordFromDao(
            state=self.state,
        )
        self.update_user_to_dao = UpdateUserToDao(
            state=self.state,
        )

    def __call__(
            self,
            user_id: str | int,
            old_password: str,
            new_password: str,
            tx: sa.Connection | None = None,
    ) -> None:
        if not user_id:
            raise ValueError("user_id 不能为空")
        if not new_password:
            raise ValueError("新密码不能为空")

        with self.state.dao.begin(tx=tx) as tx_:
            users = self.query_user_password_from_dao(
                user_id=user_id,
                tx=tx_,
            )
            if not users:
                raise Exception("当前用户不存在")
            if users[0]["password"] != old_password:
                raise Exception("原密码错误")
            self.update_user_to_dao(
                data={
                    "user_id": user_id,
                    "password": new_password,
                },
                tx=tx_,
            )


class EnsureDefaultAdmin:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_user_from_dao = QueryUserFromDao(
            state=self.state,
        )
        self.add_user_to_dao = AddUserToDao(
            state=self.state,
        )

    def __call__(
            self,
    ) -> None:
        with self.state.dao.begin() as tx:
            users = self.query_user_from_dao(
                user="admin",
                tx=tx,
            )
            if users:
                return

            admin_id = 1
            if self.query_user_from_dao(
                user_id=admin_id,
                tx=tx,
            ):
                admin_id = shared.sid.new()
            self.add_user_to_dao(
                data={
                    "id": admin_id,
                    "user": "admin",
                    "name": "管理员",
                    "type": "admin",
                    "remark": "系统管理员",
                    "password": "admin",
                    "created_by": 0,
                    "created_at": shared.util.date.now(),
                },
                update=False,
                tx=tx,
            )


class UserService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.query_user_from_dao: QueryUserFromDao | None = None
        self.query_user_list_from_dao: QueryUserListFromDao | None = None
        self.query_user_password_from_dao: QueryUserPasswordFromDao | None = None
        self.add_user_to_dao: AddUserToDao | None = None
        self.update_user_to_dao: UpdateUserToDao | None = None
        self.delete_user_from_dao: DeleteUserFromDao | None = None
        self.login: LoginUser | None = None
        self.update_user_password: UpdateUserPassword | None = None
        self.ensure_default_admin: EnsureDefaultAdmin | None = None
        if state is not None:
            self.init(state=state)

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_user_from_dao = QueryUserFromDao(
            state=self.state,
        )
        self.query_user_list_from_dao = QueryUserListFromDao(
            state=self.state,
        )
        self.query_user_password_from_dao = QueryUserPasswordFromDao(
            state=self.state,
        )
        self.add_user_to_dao = AddUserToDao(
            state=self.state,
        )
        self.update_user_to_dao = UpdateUserToDao(
            state=self.state,
        )
        self.delete_user_from_dao = DeleteUserFromDao(
            state=self.state,
        )
        self.login = LoginUser(
            state=self.state,
        )
        self.update_user_password = UpdateUserPassword(
            state=self.state,
        )
        self.ensure_default_admin = EnsureDefaultAdmin(
            state=self.state,
        )
        self.ensure_default_admin()


user = UserService()


__all__ = (
    "AddUserToDao",
    "DeleteUserFromDao",
    "EnsureDefaultAdmin",
    "LoginUser",
    "QueryUserFromDao",
    "QueryUserListFromDao",
    "QueryUserPasswordFromDao",
    "UpdateUserPassword",
    "UpdateUserToDao",
    "UserService",
    "user",
)
