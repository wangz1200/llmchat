from __future__ import annotations


TASK_TYPES = ("file.sync",)


def task_queue(name: str, task_type: str) -> str:
    task_type = str(task_type or "").strip().lower()
    return f"{name}:{task_type}" if task_type in TASK_TYPES else name
