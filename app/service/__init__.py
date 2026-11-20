"""业务服务层。

服务实现按业务拆分为 ``app/service`` 下的独立模块，模块级单例
（如 ``auth``、``chat``、``file``）由 ``run_app.py`` 注入 ``state``；
本文件提供数据表的统一初始化入口。
"""

from app.state import State
from app.store import (
    ChatLogTable,
    ChatSessionTable,
    FileChunkTable,
    FileTable,
    PasswordTable,
    ReportTable,
    ReportTemplateTable,
    TaskLogTable,
    TaskTable,
    UserTable,
)


STORE_TABLES = (
    UserTable,
    PasswordTable,
    ChatSessionTable,
    ChatLogTable,
    FileTable,
    FileChunkTable,
    TaskTable,
    TaskLogTable,
    ReportTable,
    ReportTemplateTable,
)


def init(
        state: State,
) -> dict[str, object]:
    """初始化服务层数据表。

    该函数在系统启动时调用，统一创建 ``app/store/dao.py`` 中定义的
    数据表。所有表均使用 ``checkfirst=True``，重复启动不会重建已存在的表。
    """
    if state is None or state.dao is None:
        raise ValueError("初始化 service 前必须先初始化 state.dao")
    tables: dict[str, object] = {}
    for table_class in STORE_TABLES:
        tables[table_class.TABLE_NAME] = table_class(
            state=state,
        ).create_table()
    return tables


__all__ = (
    "STORE_TABLES",
    "init",
)
