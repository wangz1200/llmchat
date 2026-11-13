from __future__ import annotations

from contextlib import contextmanager

import sqlalchemy as sa

from app import shared
from app.shared.task import TASK_TYPES, task_queue
from app.state import State
from app.store import TaskLogTable, TaskTable, UserTable


class QueryTaskFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            task_id: str | int | list[str | int] | None = None,
            name: str = "",
            type_: str | list[str] | None = None,
            status: str | list[str] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_task = self.state.dao.table.get(TaskTable.TABLE_NAME)
        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_task.c.id.label("task_id"),
            t_task.c.name.label("task_name"),
            t_task.c.type.label("task_type"),
            t_task.c.status.label("task_status"),
            t_task.c.data.label("task_data"),
            t_task.c.remark.label("task_remark"),
            t_task.c.created_by.label("user_id"),
            t_task.c.created_at.label("datetime"),
            sa.func.coalesce(t_user.c.name, "").label("user_name"),
        ).select_from(
            t_task.outerjoin(
                t_user,
                t_user.c.id == t_task.c.created_by,
            )
        )
        conditions = []
        if task_id:
            v_ = shared.util.list_(task_id)
            conditions.append(t_task.c.id.in_(v_))
        if name:
            conditions.append(t_task.c.name == name)
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_task.c.type.in_(v_))
        if status:
            v_ = shared.util.list_(status)
            conditions.append(t_task.c.status.in_(v_))
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
            return self.state.dao.list_(rows=rows)


class QueryTaskListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            task_id: str | int | list[str | int] | None = None,
            task_name: str = "",
            task_type: str | list[str] | None = None,
            task_status: str | list[str] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        t_task = self.state.dao.table.get(TaskTable.TABLE_NAME)
        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_task.c.id.label("task_id"),
            t_task.c.name.label("task_name"),
            t_task.c.type.label("task_type"),
            t_task.c.status.label("task_status"),
            t_task.c.data.label("task_data"),
            t_task.c.remark.label("task_remark"),
            t_task.c.created_by.label("user_id"),
            t_task.c.created_at.label("datetime"),
            sa.func.coalesce(t_user.c.name, "").label("user_name"),
        ).select_from(
            t_task.outerjoin(
                t_user,
                t_user.c.id == t_task.c.created_by,
            )
        )
        conditions = []
        if task_id:
            v_ = shared.util.list_(task_id)
            conditions.append(t_task.c.id.in_(v_))
        if task_name:
            conditions.append(t_task.c.name.like(f"%{task_name}%"))
        if task_type:
            v_ = shared.util.list_(task_type)
            conditions.append(t_task.c.type.in_(v_))
        if task_status:
            v_ = shared.util.list_(task_status)
            conditions.append(t_task.c.status.in_(v_))
        stmt = stmt.where(*conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_task.c.created_at.desc(),
            t_task.c.id.desc(),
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
            rows=rows
        )
        return total, list_


class AddTaskToDao:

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
        data = shared.util.list_(data)
        if not data:
            raise ValueError("任务数据不能为空")
        t_task = self.state.dao.table.get(
            name=TaskTable.TABLE_NAME,
        )
        stmt = self.state.dao.insert(
            t_task,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(data), 500):
                tx_.execute(stmt.values(data[index:index + 500]))


class UpdateTaskToDao:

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
            raise ValueError("任务数据不能为空")
        t_task = self.state.dao.table.get(
            name=TaskTable.TABLE_NAME
        )
        fields = set(t_task.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("task_id")
            if not id_:
                raise ValueError("task_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("任务更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_task)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_task.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )


class DeleteTaskFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            task_id: str | int | list[str | int],
            tx: sa.Connection | None = None,
    ) -> None:
        task_ids = shared.util.list_(task_id)
        if not task_ids:
            raise ValueError("task_id 不能为空")
        t_task = self.state.dao.table.get(
            name=TaskTable.TABLE_NAME,
        )
        t_log = self.state.dao.table.get(
            name=TaskLogTable.TABLE_NAME,
        )
        with self.state.dao.begin(tx=tx) as tx_:
            tx_.execute(
                self.state.dao.delete(t_log).where(
                    t_log.c.task_id.in_(task_ids),
                )
            )
            tx_.execute(
                self.state.dao.delete(t_task).where(
                    t_task.c.id.in_(task_ids),
                )
            )


class QueryTaskLogFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            task_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_log = self.state.dao.table.get(TaskLogTable.TABLE_NAME)
        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_log.c.id.label("log_id"),
            t_log.c.task_id.label("task_id"),
            t_log.c.status.label("log_status"),
            t_log.c.remark.label("log_remark"),
            t_log.c.created_by.label("user_id"),
            t_log.c.created_at.label("datetime"),
            sa.func.coalesce(t_user.c.name, "").label("user_name"),
        ).select_from(
            t_log.outerjoin(
                t_user,
                t_user.c.id == t_log.c.created_by,
            )
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if task_id:
            v_ = shared.util.list_(task_id)
            conditions.append(t_log.c.task_id.in_(v_))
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


class QueryTaskLogListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            task_id: str | int | list[str | int] | None = None,
            status: str | list[str] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        t_log = self.state.dao.table.get(TaskLogTable.TABLE_NAME)
        t_user = self.state.dao.table.get(UserTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_log.c.id.label("log_id"),
            t_log.c.task_id.label("task_id"),
            t_log.c.status.label("log_status"),
            t_log.c.remark.label("log_remark"),
            t_log.c.created_by.label("user_id"),
            t_log.c.created_at.label("datetime"),
            sa.func.coalesce(t_user.c.name, "").label("user_name"),
        ).select_from(
            t_log.outerjoin(
                t_user,
                t_user.c.id == t_log.c.created_by,
            )
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if task_id:
            v_ = shared.util.list_(task_id)
            conditions.append(t_log.c.task_id.in_(v_))
        if status:
            v_ = shared.util.list_(status)
            conditions.append(t_log.c.status.in_(v_))
        stmt = stmt.where(*conditions)

        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_log.c.created_at.desc(),
            t_log.c.id.desc(),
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


class AddTaskLogToDao:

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
        data = shared.util.list_(data)
        if not data:
            raise ValueError("任务日志数据不能为空")
        t_log = self.state.dao.table.get(
            name=TaskLogTable.TABLE_NAME,
        )
        stmt = self.state.dao.insert(
            t_log,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(data), 500):
                tx_.execute(stmt.values(data[index:index + 500]))


class UpdateTaskLogFromDao:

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
            raise ValueError("任务日志数据不能为空")
        t_log = self.state.dao.table.get(
            name=TaskLogTable.TABLE_NAME
        )
        fields = set(t_log.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id")
            if not id_:
                raise ValueError("id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("任务日志更新字段不能为空")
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


class DeleteTaskLogFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            log_id: str | int | list[str | int] | None = None,
            task_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        t_log = self.state.dao.table.get(
            name=TaskLogTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_log,
        )
        conditions = []
        if log_id:
            v_ = shared.util.list_(log_id)
            conditions.append(t_log.c.id.in_(v_))
        if task_id:
            v_ = shared.util.list_(task_id)
            conditions.append(t_log.c.task_id.in_(v_))
        if not conditions:
            raise ValueError("log_id 和 task_id 不能同时为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            tx_.execute(stmt)


class AddTaskToCache:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            name: str = "",
            token: str = "",
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("任务缓存数据不能为空")
        queue_name = str(name or self.state.config.redis.name).strip()
        if not queue_name:
            raise ValueError("任务队列名称不能为空")
        for item in data:
            value = dict(item)
            if token:
                value["token"] = token
            self.state.redis.push(
                data=value,
                name=task_queue(queue_name, item.get("type") or item.get("task_type")),
            )


class TaskStore:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_task_from_dao = QueryTaskFromDao(
            state=self.state,
        )
        self.query_task_list_from_dao = QueryTaskListFromDao(
            state=self.state,
        )
        self.add_task_to_dao = AddTaskToDao(
            state=self.state,
        )
        self.update_task_to_dao = UpdateTaskToDao(
            state=self.state,
        )
        self.delete_task_from_dao = DeleteTaskFromDao(
            state=self.state,
        )
        self.query_task_log_from_dao = QueryTaskLogFromDao(
            state=self.state,
        )
        self.query_task_log_list_from_dao = QueryTaskLogListFromDao(
            state=self.state,
        )
        self.add_task_log_to_dao = AddTaskLogToDao(
            state=self.state,
        )
        self.update_task_log_from_dao = UpdateTaskLogFromDao(
            state=self.state,
        )
        self.delete_task_log_from_dao = DeleteTaskLogFromDao(
            state=self.state,
        )
        self.add_task_to_cache = AddTaskToCache(
            state=self.state,
        )


class TaskProgress:

    def __init__(
            self,
            state: State,
            task_id: str | int = 0,
            user_id: str | int = 0,
    ):
        self.state = state
        self.task_id = int(task_id or 0)
        self.user_id = int(user_id or 0)
        self.store = TaskStore(
            state=self.state,
        )

    def __call__(
            self,
            remark: str,
            status: str = "running",
    ) -> None:
        if not self.task_id:
            return
        with self.state.dao.begin() as tx:
            self.store.update_task_to_dao(
                data={
                    "id": self.task_id,
                    "status": status,
                    "remark": remark,
                },
                tx=tx,
            )
            self.store.add_task_log_to_dao(
                data={
                    "id": shared.sid.new(),
                    "task_id": self.task_id,
                    "status": status,
                    "remark": remark,
                    "created_by": self.user_id,
                    "created_at": shared.util.date.now(),
                },
                tx=tx,
            )

    @contextmanager
    def node(
            self,
            name: str,
    ):
        self(remark=f"开始{name}")
        try:
            yield
        except Exception as ex:
            self(
                remark=f"{name}失败：{ex}",
                status="error",
            )
            raise
        else:
            self(remark=f"{name}完成")


class AddTask:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.store = TaskStore(
            state=self.state
        )

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
            cache: bool = True,
            token: str = "",
    ) -> list[dict]:
        values = [
            dict(item)
            for item in shared.util.list_(data)
        ]
        if not values:
            raise ValueError("任务数据不能为空")
        for item in values:
            if item.get("type") not in TASK_TYPES:
                raise ValueError(f"不支持的任务类型: {item.get('type')}")
        self.store.add_task_to_dao(
            data=values,
            update=update,
            tx=tx,
        )
        if cache:
            self.store.add_task_to_cache(
                data=values,
                token=token,
            )
        return values


class ResetTask:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.store = TaskStore(
            state=self.state,
        )

    def __call__(
            self,
            task_id: str | int | list[str | int],
            token: str = "",
    ) -> list[dict]:
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError("任务不存在")
        for item in tasks:
            if item.get("task_type") not in TASK_TYPES:
                raise ValueError(f"不支持的任务类型: {item.get('task_type')}")
        if any(item.get("task_status") == "running" for item in tasks):
            raise ValueError("任务正在执行，不能重复入队")
        values = [
            {
                "id": item["task_id"],
                "name": item["task_name"],
                "type": item["task_type"],
                "status": "waitting",
                "data": item["task_data"],
                "remark": item["task_remark"],
                "created_by": item["user_id"],
                "created_at": item["datetime"],
            }
            for item in tasks
        ]
        self.store.update_task_to_dao(
            data=[
                {"id": item["id"], "status": item["status"]}
                for item in values
            ],
        )
        self.store.add_task_to_cache(
            data=values,
            token=token,
        )
        return values


class Task:

    __tasks__: dict[str, type[Task]] = {}

    TASK_TYPE = ""

    def __init_subclass__(
            cls,
            **kwargs,
    ):
        super().__init_subclass__(**kwargs)
        if cls.TASK_TYPE and cls.TASK_TYPE not in Task.__tasks__:
            Task.__tasks__[cls.TASK_TYPE] = cls

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.store = TaskStore(
            state=self.state,
        )

    def _log(
            self,
            task_id: int,
            user_id: int,
            remark: str,
    ) -> None:
        progress = TaskProgress(
            state=self.state,
            task_id=task_id,
            user_id=user_id,
        )
        progress(remark=remark)

    def run(
            self,
            task_id: str | int,
            authorization: str = "",
    ) -> dict | None:
        raise NotImplementedError

    @classmethod
    def get(
            cls,
            name: str,
    ) -> type[Task] | None:
        return cls.__tasks__.get(
            str(name or "").strip().lower(),
        )

    @classmethod
    def create(
            cls,
            name: str,
            state: State,
    ) -> Task | None:
        task_class = cls.get(
            name=name,
        )
        if task_class is None:
            return None
        return task_class(
            state=state,
        )

