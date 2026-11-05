from __future__ import annotations

from pathlib import Path

from app.task import ROOT

import sqlalchemy as sa

from app import service
from app.state import Config, State
from app.store import init as init_vector


LIMIT_TABLE = "task_concurrency"


def concurrency_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.VARCHAR(128), primary_key=True),
        sa.Column("concurrency", sa.Integer, nullable=False),
        sa.Column("active", sa.Integer, nullable=False, default=0),
        sa.Column("created_by", sa.BIGINT, nullable=False, default=0),
        sa.Column("created_at", sa.BIGINT, nullable=False, default=0),
    ]


def initialize_tables(state: State) -> None:
    service.init(state=state)
    state.dao.table.create(
        name=LIMIT_TABLE,
        columns=concurrency_columns(),
        checkfirst=True,
    )


def create_state(config_path: str | Path) -> State:
    config = Config.load_from_yaml(Path(config_path).expanduser().resolve())
    config.root.path = str(ROOT)
    state = State()
    state.init_from_config(config)
    initialize_tables(state)
    init_vector(state=state)
    return state
