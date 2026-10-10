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
