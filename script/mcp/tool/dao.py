import json
import re
import sqlalchemy as sa

from .base import *


class ListTablesTool(Tool):

    name = "dao.table.list"
    description = "列出数据库数据表及数据表说明备注。"
    registered = True

    def run(
            self,
            db: Annotated[int | str, Field(description="数据库标识")],
    ):
        dao = self.state.dao
        if dao is None:
            raise RuntimeError("数据库连接尚未初始化")
        config = self.state.config.dao
        database = config.name
        schema = getattr(config, "schema", "public") or "public"
        with dao.connect() as conn:
            rows = conn.execute(
                sa.text("""
                SELECT
                    c.relname AS table_name,
                    COALESCE(obj_description(c.oid, 'pg_class'), '') AS table_comment
                FROM
                    pg_catalog.pg_class c
                JOIN
                    pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE
                    n.nspname = :schema
                    AND c.relkind IN ('r', 'p')
                ORDER BY
                    c.relname
                """),
                {
                    "schema": schema,
                },
            ).fetchall()
        data = [["表名", "备注"]]
        data.extend([
            [
                row[0],
                row[1],
            ]
            for row in rows
        ])
        return "\n\n".join([
            f"# 数据库 `{database}` 数据表列表",
            f"> Schema：`{schema}`",
            shared.util.markdown.table(data),
        ])
    

class ShowTableDefinition(Tool):

    name = "dao.table.definition.show"
    description = "展示数据表定义，包含数据表各类数据字段定义。"
    registered = True

    def run(
            self,
            db: Annotated[str | int, Field(description="数据库ID")],
            name: Annotated[str, Field(description="数据表名")],
    ):
        dao = self.state.dao
        if dao is None:
            raise RuntimeError("数据库连接尚未初始化")
        config = self.state.config.dao
        database = config.name
        schema = getattr(config, "schema", "public") or "public"
        with dao.connect() as conn:
            rows = conn.execute(
                sa.text("""
                SELECT
                    a.attnum AS ordinal_position,
                    a.attname AS column_name,
                    pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type,
                    CASE WHEN a.attnotnull THEN '否' ELSE '是' END AS is_nullable,
                    COALESCE(pg_catalog.pg_get_expr(ad.adbin, ad.adrelid), '') AS column_default,
                    CASE WHEN pk.attnum IS NOT NULL THEN '是' ELSE '' END AS primary_key,
                    COALESCE(pg_catalog.col_description(c.oid, a.attnum), '') AS column_comment,
                    COALESCE(pg_catalog.obj_description(c.oid, 'pg_class'), '') AS table_comment
                FROM
                    pg_catalog.pg_class c
                JOIN
                    pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                JOIN
                    pg_catalog.pg_attribute a ON a.attrelid = c.oid
                LEFT JOIN
                    pg_catalog.pg_attrdef ad ON ad.adrelid = c.oid AND ad.adnum = a.attnum
                LEFT JOIN (
                    SELECT
                        conrelid,
                        unnest(conkey) AS attnum
                    FROM
                        pg_catalog.pg_constraint
                    WHERE
                        contype = 'p'
                ) pk ON pk.conrelid = c.oid AND pk.attnum = a.attnum
                WHERE
                    n.nspname = :schema
                    AND c.relname = :table_name
                    AND c.relkind IN ('r', 'p')
                    AND a.attnum > 0
                    AND NOT a.attisdropped
                ORDER BY
                    a.attnum
                """),
                {
                    "schema": schema,
                    "table_name": name,
                },
            ).fetchall()
        if not rows:
            raise Exception(f"数据表不存在或无字段: {name}")
        data = [["序号", "字段名", "类型", "可为空", "默认值", "主键", "备注"]]
        data.extend([
            [
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                row[5],
                row[6],
            ]
            for row in rows
        ])
        return "\n\n".join([
            f"# 数据表 `{name}` 字段定义",
            f"> 数据库：`{database}`",
            f"> Schema：`{schema}`",
            f"> 表备注：{rows[0][7]}",
            shared.util.markdown.table(data),
        ])


class ExecuteSqlTool(Tool):

    name: str = "dao.sql.execute"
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


class SearchFileTopic(Tool):

    name = "dao.file.topic.search"
    description = "按一个或多个主题模糊查询文件表，返回相关文档信息。"
    registered = True

    def run(
            self,
            topics: Annotated[
                str | list[str],
                Field(description="从 vector.file.topic.search 返回的候选主题"),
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

        raw = topics
        if isinstance(topics, str):
            try:
                parsed = json.loads(topics)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                raw = parsed
        values = list(dict.fromkeys(
            str(topic).strip()
            for topic in shared.util.list_(raw)
            if str(topic).strip()
        ))
        if not values:
            raise ValueError("topics 不能为空")

        table = sa.table(
            "file",
            sa.column("id", sa.BIGINT),
            sa.column("name", sa.VARCHAR),
            sa.column("ext", sa.VARCHAR),
            sa.column("type", sa.VARCHAR),
            sa.column("topic", sa.TEXT),
        )
        conditions = [
            table.c.topic.like(
                f"%{topic.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%",
                escape="\\",
            )
            for topic in values
        ]
        stmt = dao.select(
            table.c.id.label("file_id"),
            table.c.name.label("file_name"),
            table.c.ext.label("file_ext"),
            table.c.type.label("file_type"),
            table.c.topic.label("matched_topics"),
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
        data = [["文件ID", "文件名", "扩展名", "类型", "主题"]]
        data.extend([
            ["" if value is None else str(value) for value in row]
            for row in rows
        ])
        return "\n\n".join([
            "# Topic 匹配文档",
            f"> 候选主题：{'、'.join(values)}",
            f"> 第 {page_no}/{pages or 1} 页，本页 {len(rows)} 条，共 {total} 条",
            f"> 是否有下一页：{'是' if page_no < pages else '否'}",
            shared.util.markdown.table(data),
        ])
