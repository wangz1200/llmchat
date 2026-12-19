from __future__ import annotations


TASK_TYPES = ("file.sync",)


def normalize_task_type(task_type: str) -> str:
    task_type = str(task_type or "").strip().lower()
    if task_type not in TASK_TYPES:
        raise ValueError(f"不支持的任务类型: {task_type}")
    return task_type


def task_queue(name: str, task_type: str) -> str:
    return f"{name}:{normalize_task_type(task_type)}"
