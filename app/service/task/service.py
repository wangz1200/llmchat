from __future__ import annotations

from app.state import State
from .base import *
from .helper import *


class TaskService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.query_task_from_dao: QueryTaskFromDao | None = None
        self.query_task_list_from_dao: QueryTaskListFromDao | None = None
        self.add_task_to_dao: AddTaskToDao | None = None
        self.update_task_to_dao: UpdateTaskToDao | None = None
        self.delete_task_from_dao: DeleteTaskFromDao | None = None
        self.query_task_log_from_dao: QueryTaskLogFromDao | None = None
        self.query_task_log_list_from_dao: QueryTaskLogListFromDao | None = None
        self.add_task_log_to_dao: AddTaskLogToDao | None = None
        self.update_task_log_from_dao: UpdateTaskLogFromDao | None = None
        self.delete_task_log_from_dao: DeleteTaskLogFromDao | None = None
        self.add_task_to_cache: AddTaskToCache | None = None
        self.add_task: AddTask | None = None
        self.reset_task: ResetTask | None = None
        self.sync_file_task: SyncFileTask | None = None
        if state is not None:
            self.init(
                state=state,
        )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_task_from_dao = QueryTaskFromDao(
            state=self.state,
        )
        self.query_task_list_from_dao = QueryTaskListFromDao(
            state=self.state,
        )
        self.query_task_log_from_dao = QueryTaskLogFromDao(
            state=self.state,
        )
        self.query_task_log_list_from_dao = QueryTaskLogListFromDao(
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
        self.add_task_to_cache = AddTaskToCache(
            state=self.state,
        )
        self.add_task = AddTask(
            state=self.state,
        )
        self.reset_task = ResetTask(
            state=self.state,
        )
        from .helper import SyncFileTask
        self.sync_file_task = SyncFileTask(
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

