# CODING_STYLE

> 服务层 `app/service/*.py` 的写法规范。
> 本文只规定**结构与写法**，不含任何业务语义 —— 实体一律用占位符表示，套用时按第 2 节替换。
> 判定标准：按本文写出的文件，与现有 `app/service/` 下的文件看不出差别。

## 1. 总体模型

一个模块文件 = 一个业务域，由四类元素组成：

| 元素 | 角色 | 说明 |
| --- | --- | --- |
| 处理器类（handler） | 单一动作 | 每个类只干一件事，是可调用对象；逻辑写在 `__call__` |
| 组合用例类 | 跨处理器编排 | 需要多个处理器协作时单独成类 |
| 服务门面 `*Service` | 接线 | 只负责实例化并持有处理器，不写 SQL、不做判断 |
| 模块单例 | 注入入口 | 无参构造，框架启动时调用 `.init(state)` |

处理器内部按动作分族，类名后缀区分方向：`*ToDao` 表示"写入数据层"，`*FromDao` 表示"从数据层读取或删除"。

## 2. 占位符约定（先读这节）

本文所有代码模板都用占位符，套用时按业务替换：

| 占位符 | 含义 | 取值示例 |
| --- | --- | --- |
| `<domain>` | 业务域名，用于模块文件名 `app/service/<domain>.py` | 小写下划线，如 `order` |
| `Foo` | 实体占位（大驼峰），用于类名与表类 `FooTable` | `Order` |
| `foo` | 实体占位（小写），用于变量、表对象 `t_foo`、表名 | `order` |
| `Bar` / `bar` | 关联/从属实体占位，外键写 `bar_id` | `Item` / `item` |
| `foo_id` | 主键字段/参数占位 | 与实体同名，如 `order_id` |
| `<实体>` | 中文实体名占位，**只出现在字符串里** | `订单` |
| `<通道名>` | 队列/缓存通道名占位，**只出现在字符串里** | 按通道实际名替换 |

示例列里的 `order`、`Item` 等是**虚构示意**，与本仓库任何模块无关；套用时一律替换成目标业务的真实名字。

固定不变的部分（与本仓库框架绑定，**不要**替换）：

- `self.state`、`self.state.dao`、`self.state.redis`：框架注入的运行态。
- `shared.util.list_()`：输入归一化工具。
- 审计列 `id`、`created_by`、`created_at`：全库统一，任何表都不允许更新。
- `State`、`sa.Connection`、`sa.Table` 等类型。

模板里出现的 `name`、`type`、`status`、`remark`、`data` 等是**字段占位**，按业务表结构替换；`created_at`、`created_by`、`id` 保持原名。

## 3. 文件骨架

元素顺序固定，不要调换：

```python
from __future__ import annotations

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import FooTable


class QueryFooFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            foo_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        ...


class AddFooToDao:
    ...


class UpdateFooToDao:
    ...


class DeleteFooFromDao:
    ...


class AddFooToCache:
    ...


class AddFoo:
    ...


class FooService:
    ...


foo = FooService()


__all__ = (
    "AddFoo",
    "AddFooToCache",
    "AddFooToDao",
    "DeleteFooFromDao",
    "FooService",
    "QueryFooFromDao",
    "UpdateFooToDao",
    "foo",
)
```

规则：

- 第一行必须是 `from __future__ import annotations`（下文所有 `X | None` 写法依赖它）。
- 导入分三段，段间空一行：标准库 → 三方库 → 本项目；段内按字母序；只导入用到的表。
- 类顺序：Query → Add → Update → Delete → Cache → 组合用例 → Service。
- 文件末尾固定三件套：模块单例、空两行、`__all__` 元组。
- `__all__` 按字母序、双引号、每项尾逗号；必须包含服务类与模块单例；列出的名字必须真实存在。

## 4. 排版硬规则

| 项目 | 规则 |
| --- | --- |
| 缩进 | 4 空格，不用 Tab |
| 类之间 | 空 2 行 |
| 方法之间 | 空 1 行 |
| `class X:` 之后 | 空 1 行再接 `def` |
| 字符串 | 一律双引号 |
| 多行调用/字面量 | 尾逗号，闭合括号独占一行 |
| 注释与文档串 | 不写任何注释；处理器类与方法不写 docstring |
| 类型标注 | 所有参数与返回值都要写，返回 `None` 也要写 `-> None` |
| 行宽 | 以"一个参数/一个链式调用占一行"为准，不追求单行紧凑 |

多行参数固定用 **8 空格悬挂缩进**，闭合 `):` 与 `def` 对齐并带返回标注：

```python
    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        ...
```

链式调用逐段换行，每段闭合括号独占一行：

```python
        stmt = stmt.order_by(
            t_foo.c.created_at.desc(),
            t_foo.c.id.desc(),
        ).offset(
            page_size * (page_no - 1),
        ).limit(
            page_size,
        )
```

## 5. 命名规则

| 位置 | 规则 | 示例 |
| --- | --- | --- |
| 查询类 | `Query` + `Foo` + `FromDao` | `QueryFooFromDao` |
| 分页列表类 | `Query` + `Foo` + `List` + `FromDao` | `QueryFooListFromDao` |
| 新增类 | `Add` + `Foo` + `ToDao` | `AddFooToDao` |
| 更新类 | `Update` + `Foo` + `ToDao` | `UpdateFooToDao` |
| 删除类 | `Delete` + `Foo` + `FromDao` | `DeleteFooFromDao` |
| 缓存/外发类 | `Add` + `Foo` + `ToCache` | `AddFooToCache` |
| 组合用例类 | 动词 + `Foo` | `AddFoo` |
| 服务门面 | `Foo` + `Service` | `FooService` |
| 模块单例 | 实体名小写 | `foo` |
| 表对象 | `t_` + `foo` | `t_foo`、`t_bar` |
| 主键变量 | `id_` 或 `foo_id` | 二者等价，按上下文选 |
| 归一化后的值 | `v_`（只用于 `.in_(v_)`） | `v_ = shared.util.list_(foo_id)` |
| 过滤条件 | `conditions` | `conditions.append(...)` |
| 事务连接 | 入参 `tx`，上下文内 `tx_` | `with self.state.dao.begin(tx=tx) as tx_:` |
| SQL 语句 | `stmt` / `total_stmt` | |
| 结果 | `rows`、`row`、`list_`、`total` | `total, list_ = ...` |
| 入参数据 | `data`（复用参数名） | `data = shared.util.list_(data)` |
| 预处理结果 | `updates`（更新）、`values`（新增） | |
| 与关键字/内置名冲突 | 末尾加 `_` | `type_`、`list_`、`id_` |
| 私有辅助类 | 前缀 `_` | `_Client` |

## 6. 类型标注规则

```python
    def __call__(
            self,
            foo_id: str | int | list[str | int] | None = None,
            name: str = "",
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        ...
```

| 语义 | 写法 | 默认值 |
| --- | --- | --- |
| 可选主键过滤（可单可多） | `str | int | list[str | int] | None` | `None` |
| 可选枚举/类型过滤（可单可多） | `str | list[str] | None` | `None` |
| 可选文本过滤 | `str` | `""` |
| 分页 | `int` | `page_no=1`、`page_size=30` |
| 批量写入数据 | `dict | list[dict]` | 必填 |
| 数据库连接 | `sa.Connection | None` | `None`，**固定最后一个参数** |
| 返回单/多条 | `list[dict]` | |
| 返回分页结果 | `tuple[int, list[dict]]` | 即 `(total, list_)` |
| 无返回 | `None` | 写 `-> None` |

要点：一律 PEP 604 的 `X | Y`，不写 `Optional[X]`；服务类属性写 `Foo | None` 并在 `__init__` 里先置 `None`。

## 7. 处理器模板

### 7.1 查询类（QueryFooFromDao）

```python
class QueryFooFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            foo_id: str | int | list[str | int] | None = None,
            name: str = "",
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_foo = self.state.dao.table.get(FooTable.TABLE_NAME)
        t_bar = self.state.dao.table.get(BarTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_foo.c.id.label("foo_id"),
            t_foo.c.name.label("foo_name"),
            t_foo.c.created_by.label("created_by"),
            t_foo.c.created_at.label("datetime"),
            sa.func.coalesce(t_bar.c.name, "").label("bar_name"),
        ).select_from(
            t_foo.outerjoin(
                t_bar,
                t_bar.c.id == t_foo.c.bar_id,
            )
        )
        conditions = []
        if foo_id:
            v_ = shared.util.list_(foo_id)
            conditions.append(t_foo.c.id.in_(v_))
        if name:
            conditions.append(t_foo.c.name == name)
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
            return self.state.dao.list_(rows=rows)
```

要点：

- 每一列都用 `.label(...)` 取对外名字，对外名可与列名不同（`id -> foo_id`）；不要 `select` 整表。
- 需要补显示信息时用 `outerjoin` + `coalesce(..., "")`，让缺失关联也有默认值。
- 过滤器用 `conditions` + `v_`；每个 `if` 只追加一个条件，末尾统一 `stmt = stmt.where(*conditions)`。
- 查询类**必须**至少给一个条件，否则 `raise Exception("查询参数不能为空")`。
- 查询类取表用**单行**位置参数写法。

### 7.2 分页列表类（QueryFooListFromDao）

```python
        conditions = []
        if foo_id:
            v_ = shared.util.list_(foo_id)
            conditions.append(t_foo.c.id.in_(v_))
        if name:
            conditions.append(t_foo.c.name.like(f"%{name}%"))
        stmt = stmt.where(*conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_foo.c.created_at.desc(),
            t_foo.c.id.desc(),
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
            list_ = self.state.dao.list_(rows=rows)
        return total, list_
```

要点：

- 列表查询**不加**"至少一个条件"的守卫，允许全量分页。
- `total_stmt` 必须在加 `order_by/offset/limit` **之前**，基于同一个 `stmt` 构建（`count()` 套 `stmt.subquery()`）。
- 排序固定 `created_at desc, id desc` 双键，保证分页稳定。
- 偏移量写 `page_size * (page_no - 1)`。
- 返回 `(total, list_)`，`total` 用 `.scalar() or 0` 兜底。

### 7.3 新增类（AddFooToDao）

```python
    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("<实体>数据不能为空")
        t_foo = self.state.dao.table.get(
            name=FooTable.TABLE_NAME,
        )
        stmt = self.state.dao.insert(
            t_foo,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(data), 500):
                tx_.execute(stmt.values(data[index:index + 500]))
```

要点：`update` 三态（`None` 普通插入 / `True` 冲突则更新 / `False` 冲突则忽略）由 DAO 方言实现，处理器只透传；批量固定按 500 分片；写入类取表用**多行 `name=`** 写法。

### 7.4 更新类（UpdateFooToDao）

```python
    def __call__(
            self,
            data: dict | list[dict],
            tx: sa.Connection | None = None,
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("<实体>数据不能为空")
        t_foo = self.state.dao.table.get(
            name=FooTable.TABLE_NAME
        )
        fields = set(t_foo.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("foo_id")
            if not id_:
                raise ValueError("foo_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("<实体>更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_foo)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_foo.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )
```

要点：

- 可更新字段 = 表全部列 − `{id, created_by, created_at}`；调用方多传的字段被静默丢弃。
- 主键兼容 `id` 与 `foo_id` 两种键名（上层 API 习惯传后者）。
- 归一化、校验、组装 `updates` 全部在 `with` **之外**完成；校验失败不产生任何事务动作。
- 基础语句 `stmt = self.state.dao.update(t_foo)` 在 `with` 之前构建，事务内只 `execute`。

### 7.5 删除类（DeleteFooFromDao）

```python
    def __call__(
            self,
            foo_id: str | int | list[str | int] | None = None,
            bar_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        t_foo = self.state.dao.table.get(
            name=FooTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_foo,
        )
        conditions = []
        if foo_id:
            v_ = shared.util.list_(foo_id)
            conditions.append(t_foo.c.id.in_(v_))
        if bar_id:
            v_ = shared.util.list_(bar_id)
            conditions.append(t_foo.c.bar_id.in_(v_))
        if not conditions:
            raise ValueError("foo_id 和 bar_id 不能同时为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            tx_.execute(stmt)
```

要点：删除**必须**至少有一个过滤条件，禁止无条件删除；涉及从属表时先删从属表、再删主表，且都在同一个 `tx_` 上执行（同事务）。

### 7.6 缓存/外发类（AddFooToCache）

```python
class AddFooToCache:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            name: str = "<通道名>",
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("<实体>缓存数据不能为空")
        for item in data:
            self.state.redis.push(
                data=item,
                name=name,
            )
```

要点：面向消息/缓存通道的处理器**不接 `tx`**，不进事务；`name` 是通道（队列）路由名；逐条推送，推的是"待处理指令"而不是完整业务对象。

### 7.7 组合用例类（AddFoo）

```python
class AddFoo:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.add_foo_to_dao = AddFooToDao(
            state=self.state,
        )
        self.add_foo_to_cache = AddFooToCache(
            state=self.state,
        )

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
            cache: bool = True,
    ) -> list[dict]:
        values = [
            dict(item)
            for item in shared.util.list_(data)
        ]
        if not values:
            raise ValueError("<实体>数据不能为空")
        self.add_foo_to_dao(
            data=values,
            update=update,
            tx=tx,
        )
        if cache:
            self.add_foo_to_cache(
                data=values,
            )
        return values
```

要点：需要多个处理器协作时单独成类；依赖在 `__init__` 里实例化（属性名与类名同形）；用 `tx` 让多个写入共享同一事务；"落库 + 投递"两步走；返回归一化后的 `values` 供上层复用；开关类参数（如 `cache`）默认 `True`。

### 7.8 服务门面（FooService）

```python
class FooService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.query_foo_from_dao: QueryFooFromDao | None = None
        self.add_foo_to_dao: AddFooToDao | None = None
        self.add_foo: AddFoo | None = None
        if state is not None:
            self.init(
                state=state,
        )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.query_foo_from_dao = QueryFooFromDao(
            state=self.state,
        )
        self.add_foo_to_dao = AddFooToDao(
            state=self.state,
        )
        self.add_foo = AddFoo(
            state=self.state,
        )


foo = FooService()
```

要点：门面只做接线，不写 SQL、不做业务判断；每个属性先在 `__init__` 里声明为 `None`（带类型标注），再在 `init(state)` 里绑定；属性名与其承载的处理器同名；模块末尾无参构造出单例，由框架启动时调用 `.init(state)` 注入。

## 8. 事务约定

- 所有涉及数据库的 `__call__`，最后一个参数固定为 `tx: sa.Connection | None = None`。
- 统一写法 `with self.state.dao.begin(tx=tx) as tx_:`，块内只用 `tx_.execute(...)`。
- 传入 `tx` 时 `begin` 直接沿用该连接（不嵌套事务），因此多个处理器传同一个 `tx` 即共享同一事务。
- SQL 语句在 `with` **之前**构建（`select/insert/update/delete` 都是纯构造，不触碰连接），`with` 内只做执行。
- 数据预处理（归一化、类型/空值校验、组装 `updates`）一律放在 `with` **之外**：校验失败不产生任何事务动作。
- 读取结果统一 `self.state.dao.list_(rows=rows)` 转成 `list[dict]`；计数用 `tx_.execute(total_stmt).scalar() or 0`。

## 9. 错误处理

统一 `raise`，文案用中文、短句、点明字段，不带错误码：

| 场景 | 写法 |
| --- | --- |
| 批量数据为空 | `raise ValueError("<实体>数据不能为空")` |
| 缺主键 | `raise ValueError("foo_id 不能为空")` |
| 没有可更新字段 | `raise ValueError("<实体>更新字段不能为空")` |
| 查询无任何条件 | `raise Exception("查询参数不能为空")` |
| 删除无任何条件 | `raise ValueError("foo_id 和 bar_id 不能同时为空")` |
| 业务前置条件不满足 | `raise ValueError("<实体><具体原因>")` |

不自定义异常类、不打日志、不 `print`、不 `try/except` 吞异常 —— 异常统一由上层 API 层捕获并转成返回体。

## 10. 套用步骤（新业务域）

1. 定名：确定 `<domain>`、`Foo`、`foo`、`foo_id` 与中文实体名 `<实体>`。
2. 建文件 `app/service/<domain>.py`，按第 3 节骨架铺好类与 `__all__`。
3. 逐个填处理器：按第 7 节选对应模板，把 `Foo/foo/t_foo/foo_id` 替换成业务名。
4. 需要多步协作时补组合用例类（7.7），需要排队/缓存时补 `*ToCache`（7.6）。
5. 门面接线：在 `FooService.__init__` 声明属性、`init(state)` 绑定实例（7.8）。
6. 用第 11 节清单逐条自查。

## 11. 自检清单

- [ ] 首行 `from __future__ import annotations`；导入三段、段内字母序、只导入用到的表
- [ ] 类名符合第 5 节命名表；类顺序 Query → Add → Update → Delete → Cache → 组合 → Service
- [ ] 每个处理器只持 `self.state`，逻辑全在 `__call__`（门面除外）
- [ ] 多行参数 8 空格悬挂缩进，闭合行带返回标注
- [ ] 所有参数、返回值都有标注；`tx: sa.Connection | None = None` 在最后
- [ ] 入参先 `shared.util.list_()` 归一化再判空，文案为 `"<实体>数据不能为空"`
- [ ] 查询过滤用 `conditions` + `v_ = shared.util.list_(...)`，末尾统一 `stmt = stmt.where(*conditions)`
- [ ] 查询类至少一个条件；列表类不加该守卫但 `total_stmt` 在分页前构建
- [ ] 更新白名单排除 `id/created_by/created_at`；主键兼容 `id` 与 `foo_id`
- [ ] 删除至少一个条件，禁止无条件删除
- [ ] 语句在 `with` 外构建，`with self.state.dao.begin(tx=tx) as tx_:` 内只执行
- [ ] 批量写入按 500 分片；`*ToCache` 不接 `tx`
- [ ] 无注释、无 docstring；双引号；多行尾逗号；类间空两行、方法间空一行、`class` 后空一行
- [ ] 文件末尾：模块单例、空两行、`__all__`（字母序、双引号、尾逗号、名字真实存在）
