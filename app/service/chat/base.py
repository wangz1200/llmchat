from __future__ import annotations

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import ChatSessionTable, ChatLogTable


class QueryChatSessionFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            session_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_session = self.state.dao.table.get(ChatSessionTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_session.c.id.label("session_id"),
            t_session.c.name.label("session_name"),
            t_session.c.remark.label("session_remark"),
            t_session.c.summary.label("session_summary"),
            t_session.c.created_by.label("user_id"),
            t_session.c.created_at.label("datetime"),
        )
        conditions = []
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_session.c.id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_session.c.created_by.in_(v_))
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return list_


class QueryChatSessionListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            session_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30
        t_session = self.state.dao.table.get(ChatSessionTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_session.c.id.label("session_id"),
            t_session.c.name.label("session_name"),
            t_session.c.remark.label("session_remark"),
            t_session.c.summary.label("session_summary"),
            t_session.c.created_by.label("user_id"),
            t_session.c.created_at.label("datetime"),
        )
        conditions = []
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_session.c.id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_session.c.created_by.in_(v_))
        stmt = stmt.where(*conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_session.c.created_at.desc(),
            t_session.c.id.desc(),
        ).offset(
            page_size * (page_no - 1),
        ).limit(
            page_size,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            total = tx_.execute(total_stmt).scalar() or 0
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return total, list_


class AddChatSessionToDao:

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
    ) -> None:
        data = [dict(item) for item in shared.util.list_(data)]
        if not data:
            raise ValueError("会话数据不能为空")
        t_session = self.state.dao.table.get(
            name=ChatSessionTable.TABLE_NAME,
        )
        fields = set(t_session.c.keys())
        values = [
            {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            for item in data
        ]
        stmt = self.state.dao.insert(
            t_session,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(values), 500):
                tx_.execute(stmt.values(values[index:index + 500]))


class UpdateChatSessionToDao:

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
            raise ValueError("会话数据不能为空")
        t_session = self.state.dao.table.get(
            name=ChatSessionTable.TABLE_NAME,
        )
        fields = set(t_session.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("session_id")
            if not id_:
                raise ValueError("session_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("会话更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_session)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_session.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )


class DeleteChatSessionFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            session_id: str | int | list[str | int] | None = None,
            user_id: str | int | None = None,
            tx: sa.Connection | None = None,
            *,
            with_log: bool = False,
    ) -> None:
        t_session = self.state.dao.table.get(
            name=ChatSessionTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_session,
        )
        conditions = []
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_session.c.id.in_(v_))
        if user_id:
            conditions.append(t_session.c.created_by == user_id)
        if not conditions:
            raise ValueError("session_id 不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            if with_log:
                t_log = self.state.dao.table.get(name=ChatLogTable.TABLE_NAME)
                sessions = self.state.dao.select(t_session.c.id).where(*conditions)
                tx_.execute(
                    self.state.dao.delete(t_log).where(
                        t_log.c.session_id.in_(sessions),
                    ),
                )
            tx_.execute(stmt)


class QueryChatLogFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            session_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            roles: list[str] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_log = self.state.dao.table.get(ChatLogTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_log.c.id.label("log_id"),
            t_log.c.session_id.label("session_id"),
            t_log.c.role.label("role"),
            t_log.c.content.label("content"),
            t_log.c.extra.label("extra"),
            t_log.c.order.label("order"),
            t_log.c.created_by.label("user_id"),
            t_log.c.created_at.label("datetime"),
        ).order_by(
            t_log.c.order,
            t_log.c.created_at,
            t_log.c.id,
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_log.c.session_id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_log.c.created_by.in_(v_))
        if roles:
            conditions.append(t_log.c.role.in_(roles))
        else:
            stmt = stmt.where(t_log.c.role != "summary")
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return list_


class QueryChatLogListFromDao:

    def __init__(
        self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            session_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30
        t_log = self.state.dao.table.get(ChatLogTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_log.c.id.label("log_id"),
            t_log.c.session_id.label("session_id"),
            t_log.c.role.label("role"),
            t_log.c.content.label("content"),
            t_log.c.extra.label("extra"),
            t_log.c.order.label("order"),
            t_log.c.created_by.label("user_id"),
            t_log.c.created_at.label("datetime"),
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_log.c.session_id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_log.c.created_by.in_(v_))
        stmt = stmt.where(t_log.c.role != "summary", *conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_log.c.order,
            t_log.c.created_at,
            t_log.c.id,
        ).offset(
            page_size * (page_no - 1),
        ).limit(
            page_size,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            total = tx_.execute(total_stmt).scalar() or 0
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return total, list_


class AddChatLogToDao:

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
    ) -> None:
        data = [dict(item) for item in shared.util.list_(data)]
        if not data:
            raise ValueError("日志数据不能为空")
        t_log = self.state.dao.table.get(
            name=ChatLogTable.TABLE_NAME,
        )
        fields = set(t_log.c.keys())
        created_at = shared.util.date.now()
        values = []
        for item in data:
            item["id"] = item.get("id") or shared.sid.new()
            item["created_at"] = item.get("created_at") or created_at
            values.append({
                key: field_value
                for key, field_value in item.items()
                if key in fields
            })
        stmt = self.state.dao.insert(
            t_log,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(values), 500):
                tx_.execute(stmt.values(values[index:index + 500]))


class UpdateChatLogToDao:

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
            raise ValueError("日志数据不能为空")
        t_log = self.state.dao.table.get(
            name=ChatLogTable.TABLE_NAME,
        )
        fields = set(t_log.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("log_id")
            if not id_:
                raise ValueError("log_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("日志更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_log)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_log.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )


class DeleteChatLogFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            session_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        t_log = self.state.dao.table.get(
            name=ChatLogTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_log,
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if session_id:
            v_ = shared.util.list_(session_id)
            conditions.append(t_log.c.session_id.in_(v_))
        if not conditions:
            raise ValueError("log_id 和 session_id 不能同时为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            tx_.execute(stmt)


class ChatStore:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_chat_session_from_dao = QueryChatSessionFromDao(state=self.state)
        self.query_chat_session_list_from_dao = QueryChatSessionListFromDao(state=self.state)
        self.add_chat_session_to_dao = AddChatSessionToDao(state=self.state)
        self.update_chat_session_to_dao = UpdateChatSessionToDao(state=self.state)
        self.delete_chat_session_from_dao = DeleteChatSessionFromDao(state=self.state)
        self.query_chat_log_from_dao = QueryChatLogFromDao(state=self.state)
        self.query_chat_log_list_from_dao = QueryChatLogListFromDao(state=self.state)
        self.add_chat_log_to_dao = AddChatLogToDao(state=self.state)
        self.update_chat_log_to_dao = UpdateChatLogToDao(state=self.state)
        self.delete_chat_log_from_dao = DeleteChatLogFromDao(state=self.state)

