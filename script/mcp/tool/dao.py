import json
import re
import httpx
import sqlalchemy as sa

from .base import *


def _resolve_db_source(
        state: State,
        db: str | int = "default",
):
    if str(db).strip().lower() == "default":
        return vars(state.config.dao).copy()
    url = state.config.domain.url
    response = httpx.get(
        url,
        params={"db": db},
        timeout=10.0,
    )
    response.raise_for_status()
    args = response.json()
    return args


class ListTablesTool(Tool):

    name = "dao_table_list"
    description = "列出数据库数据表及数据表说明备注。"
    registered = True

    def _list_mysql_table(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        table = shared.util.list_(table)
        engine = sa.create_engine(
            sa.URL.create(
                drivername="mysql+pymysql",
                host=args.get("host"),
                port=args.get("port"),
                username=args.get("user"),
                password=args.get("password"),
                database=args.get("name"),
            ),
            pool_pre_ping=True,
        )
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    sa.text("""
                    SELECT
                        TABLE_NAME AS table_name,
                        COALESCE(TABLE_COMMENT, '') AS table_comment
                    FROM information_schema.TABLES
                    WHERE TABLE_SCHEMA = :database
                      AND TABLE_TYPE = 'BASE TABLE'
                      AND (:has_filter = 0 OR TABLE_NAME IN :table_names)
                    ORDER BY TABLE_NAME
                    """).bindparams(sa.bindparam("table_names", expanding=True)),
                    {
                        "database": args.get("name"),
                        "has_filter": int(bool(table)),
                        "table_names": table or [""],
                    },
                ).mappings().all()
        finally:
            engine.dispose()
        data = [["表名", "备注"]]
        data.extend([[row["table_name"], row["table_comment"]] for row in rows])
        return "\n\n".join([
            f"# 数据库 `{args.get('name')}` 数据表列表",
            shared.util.markdown.table(data),
        ])

    def _list_postgres_table(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        table = shared.util.list_(table)
        schema = args.get("schema", "public")
        engine = sa.create_engine(
            sa.URL.create(
                drivername=args.get("driver") or "postgresql+psycopg2",
                host=args.get("host"),
                port=args.get("port") or 5432,
                username=args.get("user"),
                password=args.get("password"),
                database=args.get("name"),
            ),
            pool_pre_ping=True,
        )
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    sa.text("""
                    SELECT
                        c.relname AS table_name,
                        COALESCE(obj_description(c.oid, 'pg_class'), '') AS table_comment
                    FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = :schema
                      AND c.relkind IN ('r', 'p')
                      AND (:has_filter = 0 OR c.relname IN :table_names)
                    ORDER BY c.relname
                    """).bindparams(sa.bindparam("table_names", expanding=True)),
                    {
                        "schema": schema,
                        "has_filter": int(bool(table)),
                        "table_names": table or [""],
                    },
                ).mappings().all()
        finally:
            engine.dispose()
        data = [["表名", "备注"]]
        data.extend([[row["table_name"], row["table_comment"]] for row in rows])
        return "\n\n".join([
            f"# 数据库 `{args.get('name')}` 数据表列表",
            f"> Schema：`{schema}`",
            shared.util.markdown.table(data),
        ])

    def _list_kingbase_table(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        return self._list_postgres_table(args=args, table=table)

    def _run(
            self,
            db: str | int,
            table: str | list[str] | None = None,
    ):
        args = _resolve_db_source(
            db=db,
            state=self.state,
        )
        db_type = str(args.get("type") or "").strip().lower()
        match db_type:
            case "mysql":
                return self._list_mysql_table(args=args, table=table)
            case "postgres" | "postgresql":
                return self._list_postgres_table(args=args, table=table)
            case "kingbase" | "kingbasees":
                return self._list_kingbase_table(args=args, table=table)
            case _:
                raise ValueError(f"不支持的数据库类型: {db_type}")

    def run(
            self,
            db: Annotated[int | str, Field(description="数据库标识")],
    ):
        return self._run(db=db)


class ShowTableDefinition(Tool):

    name = "dao_table_definition_show"
    description = "展示数据表定义，包含数据表各类数据字段定义。"
    registered = True

    def _show_mysql_table_defination(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        table = shared.util.list_(table)
        engine = sa.create_engine(
            sa.URL.create(
                drivername="mysql+pymysql",
                host=args.get("host"),
                port=args.get("port"),
                username=args.get("user"),
                password=args.get("password"),
                database=args.get("name"),
            ),
            pool_pre_ping=True,
        )
        try:
            table_sql = sa.text("""
                SELECT
                    t.TABLE_NAME AS table_name,
                    COALESCE(t.TABLE_COMMENT, '') AS table_comment
                FROM information_schema.TABLES t
                WHERE t.TABLE_SCHEMA = :database
                  AND t.TABLE_TYPE = 'BASE TABLE'
                  AND (:has_filter = 0 OR t.TABLE_NAME IN :table_names)
                ORDER BY t.TABLE_NAME
            """).bindparams(
                sa.bindparam("table_names", expanding=True),
            )
            column_sql = sa.text("""
                SELECT
                    c.TABLE_NAME AS table_name,
                    c.ORDINAL_POSITION AS ordinal_position,
                    c.COLUMN_NAME AS column_name,
                    c.COLUMN_TYPE AS data_type,
                    c.IS_NULLABLE AS is_nullable,
                    c.COLUMN_DEFAULT AS column_default,
                    CASE WHEN c.COLUMN_KEY = 'PRI' THEN '是' ELSE '' END AS primary_key,
                    COALESCE(c.COLUMN_COMMENT, '') AS column_comment
                FROM information_schema.COLUMNS c
                WHERE c.TABLE_SCHEMA = :database
                  AND (:has_filter = 0 OR c.TABLE_NAME IN :table_names)
                ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION
            """).bindparams(
                sa.bindparam("table_names", expanding=True),
            )
            params = {
                "database": args.get("name"),
                "has_filter": int(bool(table)),
                "table_names": table or [""],
            }
            with engine.connect() as conn:
                table_rows = conn.execute(table_sql, params).mappings().all()
                column_rows = conn.execute(column_sql, params).mappings().all()
            columns_by_table: dict[str, list[dict]] = {}
            for row in column_rows:
                columns_by_table.setdefault(str(row["table_name"]), []).append({
                    "ordinal_position": row["ordinal_position"],
                    "column_name": row["column_name"],
                    "data_type": row["data_type"],
                    "is_nullable": row["is_nullable"],
                    "column_default": row["column_default"],
                    "primary_key": row["primary_key"],
                    "column_comment": row["column_comment"],
                })
            sections = [
                f"# MySQL 数据表定义",
                f"> 数据库：`{params['database']}`",
            ]
            for row in table_rows:
                table_name = str(row["table_name"])
                columns = columns_by_table[table_name]
                data = [[
                    "序号",
                    "字段名",
                    "类型",
                    "可为空",
                    "默认值",
                    "主键",
                    "备注",
                ]]
                data.extend([
                    [
                        column["ordinal_position"],
                        column["column_name"],
                        column["data_type"],
                        column["is_nullable"],
                        column["column_default"],
                        column["primary_key"],
                        column["column_comment"],
                    ]
                    for column in columns
                ])
                sections.extend([
                    f"## 数据表 `{table_name}`",
                    f"> 表备注：{row['table_comment']}",
                    shared.util.markdown.table(data),
                ])
            if not table_rows:
                sections.append("> 未找到符合条件的数据表。")
            return "\n\n".join(sections)
        finally:
            engine.dispose()

    def _show_postgres_table_defination(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        table = shared.util.list_(table)
        schema = args.get("schema", "public")
        engine = sa.create_engine(
            sa.URL.create(
                drivername=args.get("driver") or "postgresql+psycopg2",
                host=args.get("host"),
                port=args.get("port") or 5432,
                username=args.get("user"),
                password=args.get("password"),
                database=args.get("name"),
            ),
            pool_pre_ping=True,
        )
        try:
            table_sql = sa.text("""
                SELECT
                    c.relname AS table_name,
                    COALESCE(obj_description(c.oid, 'pg_class'), '') AS table_comment
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = :schema
                  AND c.relkind IN ('r', 'p')
                  AND (:has_filter = 0 OR c.relname IN :table_names)
                ORDER BY c.relname
            """).bindparams(sa.bindparam("table_names", expanding=True))
            column_sql = sa.text("""
                SELECT
                    c.relname AS table_name,
                    a.attnum AS ordinal_position,
                    a.attname AS column_name,
                    pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type,
                    CASE WHEN a.attnotnull THEN '否' ELSE '是' END AS is_nullable,
                    COALESCE(pg_catalog.pg_get_expr(ad.adbin, ad.adrelid), '') AS column_default,
                    CASE WHEN pk.attnum IS NOT NULL THEN '是' ELSE '' END AS primary_key,
                    COALESCE(pg_catalog.col_description(c.oid, a.attnum), '') AS column_comment
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
                LEFT JOIN pg_catalog.pg_attrdef ad
                  ON ad.adrelid = c.oid AND ad.adnum = a.attnum
                LEFT JOIN (
                    SELECT conrelid, unnest(conkey) AS attnum
                    FROM pg_catalog.pg_constraint
                    WHERE contype = 'p'
                ) pk ON pk.conrelid = c.oid AND pk.attnum = a.attnum
                WHERE n.nspname = :schema
                  AND c.relkind IN ('r', 'p')
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                  AND (:has_filter = 0 OR c.relname IN :table_names)
                ORDER BY c.relname, a.attnum
            """).bindparams(sa.bindparam("table_names", expanding=True))
            params = {
                "schema": schema,
                "has_filter": int(bool(table)),
                "table_names": table or [""],
            }
            with engine.connect() as conn:
                table_rows = conn.execute(table_sql, params).mappings().all()
                column_rows = conn.execute(column_sql, params).mappings().all()
            columns_by_table: dict[str, list[dict]] = {}
            for row in column_rows:
                columns_by_table.setdefault(str(row["table_name"]), []).append(row)
            sections = [
                "# PostgreSQL 数据表定义",
                f"> 数据库：`{args.get('name')}`",
                f"> Schema：`{schema}`",
            ]
            for row in table_rows:
                table_name = str(row["table_name"])
                data = [["序号", "字段名", "类型", "可为空", "默认值", "主键", "备注"]]
                data.extend([
                    [
                        column["ordinal_position"],
                        column["column_name"],
                        column["data_type"],
                        column["is_nullable"],
                        column["column_default"],
                        column["primary_key"],
                        column["column_comment"],
                    ]
                    for column in columns_by_table[table_name]
                ])
                sections.extend([
                    f"## 数据表 `{table_name}`",
                    f"> 表备注：{row['table_comment']}",
                    shared.util.markdown.table(data),
                ])
            if not table_rows:
                sections.append("> 未找到符合条件的数据表。")
            return "\n\n".join(sections)
        finally:
            engine.dispose()

    def _show_kingbase_table_defination(
            self,
            args: dict,
            table: str | list[str] | None = None,
    ):
        return self._show_postgres_table_defination(
            args=args,
            table=table,
        )

    def run(
            self,
            db: Annotated[str | int, Field(description="数据库ID")],
            name: Annotated[str, Field(description="数据表名")],
    ):
        args = _resolve_db_source(
            db=db,
            state=self.state,
        )
        db_type = str(args.get("type") or "").strip().lower()
        match db_type:
            case "mysql":
                return self._show_mysql_table_defination(
                    args=args,
                    table=name,
                )
            case "postgres" | "postgresql":
                return self._show_postgres_table_defination(
                    args=args,
                    table=name,
                )
            case "kingbase" | "kingbasees":
                return self._show_kingbase_table_defination(
                    args=args,
                    table=name,
                )
            case _:
                raise ValueError(f"不支持的数据库类型: {db_type}")


class ExecuteSqlTool(Tool):

    name: str = "dao_sql_execute"
    description = "执行只读 SQL 查询语句"

    def run(
            self,
            db: Annotated[int | str, Field(description="数据库标识")],
            stmt: Annotated[str, Field(description="SQL 语句")],
    ):
        dao = self.state.dao
        if dao is None:
            raise RuntimeError("数据库连接尚未初始化")
        config = self.state.config.dao
        database = config.name
        schema = getattr(config, "schema", "public") or "public"
        statement = str(stmt or "").strip()
        if not statement:
            raise ValueError("SQL 语句不能为空")
        statement = re.sub(
            r"^(?:--[^\n]*\n|/\*.*?\*/\s*)+",
            "",
            statement,
            flags=re.DOTALL,
        ).strip()
        if statement.endswith(";"):
            statement = statement[:-1].rstrip()
        if ";" in statement:
            raise ValueError("只允许执行单条只读 SQL")
        if not re.match(r"^(select|with)\b", statement, flags=re.IGNORECASE):
            raise ValueError("只允许执行 SELECT 或 WITH 查询")
        if re.search(
                r"\b(insert|update|delete|merge|drop|alter|truncate|create|grant|revoke|copy|call|do|vacuum|refresh)\b",
                statement,
                flags=re.IGNORECASE,
        ):
            raise ValueError("SQL 包含不允许的写操作或管理操作")
        with dao.begin() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(sa.text("SET TRANSACTION READ ONLY"))
            result = conn.execute(sa.text(statement))
            if not result.returns_rows:
                raise ValueError("SQL 未返回查询结果")
            columns = list(result.keys())
            rows = result.fetchall()
        data = [columns]
        data.extend([
            [
                "" if value is None else value
                for value in row
            ]
            for row in rows
        ])
        return "\n\n".join([
            f"# 数据库 `{database}` SQL 执行结果",
            f"> Schema：`{schema}`",
            f"> 返回行数：{len(rows)}",
            "",
            shared.util.markdown.table(data),
        ])


class ListKbTableListTool(ListTablesTool):

    name = "dao_kb_table_list"
    description = "列出知识库相关的 file 和 file_chunk 数据表。"

    def run(
            self,
    ):
        return self._run(
            db="default",
            table=["file", "file_chunk"],
        )


class ShowKbTableDefinationTool(ShowTableDefinition):

    name = "dao_kb_table_definition_show"
    description = "展示知识库 file 和 file_chunk 数据表定义。"

    def run(
            self,
    ):
        return super().run(
            db="default",
            name=["file", "file_chunk"],
        )



class ExecuteKbDaoSqlTool(ExecuteSqlTool):

    name = "dao_kb_sql_execute"
    description = "在知识库默认数据源中执行只读 SQL 查询语句。"

    def run(
            self,
            stmt: Annotated[str, Field(description="SQL 语句")],
    ):
        return super().run(
            db="default",
            stmt=stmt,
        )


class SearchFileWiki(Tool):

    name = "dao_file_wiki_search"
    description = "按一个或多个 Wiki 模糊查询文件表，返回相关文档信息。"
    registered = True

    def run(
            self,
            wikis: Annotated[
                str | list[str],
                Field(description="从 vector_file_wiki_search 返回的候选 Wiki"),
            ],
            page_no: Annotated[
                int,
                Field(description="页码，从 1 开始"),
            ] = 1,
            page_size: Annotated[
                int,
                Field(description="每页返回文档数"),
            ] = 20,
    ) -> str:
        dao = self.state.dao
        if dao is None:
            raise RuntimeError("数据库连接尚未初始化")
        page_no = int(page_no)
        page_size = int(page_size)
        if page_no < 1:
            raise ValueError("page_no 必须大于等于 1")
        if page_size < 1:
            raise ValueError("page_size 必须大于等于 1")

        raw = wikis
        if isinstance(wikis, str):
            try:
                parsed = json.loads(wikis)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                raw = parsed
        values = list(dict.fromkeys(
            str(wiki).strip()
            for wiki in shared.util.list_(raw)
            if str(wiki).strip()
        ))
        if not values:
            raise ValueError("wikis 不能为空")

        table = sa.table(
            "file",
            sa.column("id", sa.BIGINT),
            sa.column("name", sa.VARCHAR),
            sa.column("ext", sa.VARCHAR),
            sa.column("type", sa.VARCHAR),
            sa.column("wiki", sa.TEXT),
        )
        conditions = [
            table.c.wiki.like(
                f"%{wiki.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%",
                escape="\\",
            )
            for wiki in values
        ]
        stmt = dao.select(
            table.c.id.label("file_id"),
            table.c.name.label("file_name"),
            table.c.ext.label("file_ext"),
            table.c.type.label("file_type"),
            table.c.wiki.label("matched_wikis"),
        ).where(
            sa.or_(*conditions),
        )
        count = dao.select(
            sa.func.count(),
        ).select_from(stmt.subquery())
        total = int(next(iter(dao.execute(count)))[0] or 0)
        stmt = stmt.order_by(
            table.c.id,
        ).offset(
            (page_no - 1) * page_size,
        ).limit(
            page_size,
        )

        rows = list(dao.execute(stmt))
        pages = (total + page_size - 1) // page_size
        data = [["文件ID", "文件名", "扩展名", "类型", "Wiki"]]
        data.extend([
            ["" if value is None else str(value) for value in row]
            for row in rows
        ])
        return "\n\n".join([
            "# Wiki 匹配文档",
            f"> 候选 Wiki：{'、'.join(values)}",
            f"> 第 {page_no}/{pages or 1} 页，本页 {len(rows)} 条，共 {total} 条",
            f"> 是否有下一页：{'是' if page_no < pages else '否'}",
            shared.util.markdown.table(data),
        ])
