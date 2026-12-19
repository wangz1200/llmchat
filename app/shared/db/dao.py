from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from types import ModuleType
from typing import Iterator

import sqlalchemy as sa
from sqlalchemy.dialects import registry
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.postgresql.psycopg2 import PGDialect_psycopg2


__all__ = (
    "Table",
    "DAO",
    "MySQL",
    "Postgres",
    "Kingbase",
)


class Table:

    def __init__(
            self,
            engine: sa.Engine,
            metadata: sa.MetaData,
            **kwargs,
    ):
        super().__init__()
        self.client = engine
        self.metadata = metadata

    def __getitem__(self, item):
        return self.metadata.tables.get(item, None)

    def get(
        self,
        name: str,
    ):
        t = self.metadata.tables.get(name, None)
        return t

    def register(
            self,
            name: str,
            *columns,
            **kwargs,
    ):
        t = sa.Table(
            name, self.metadata,
            *columns,
            **kwargs,
        )
        return t

    def create(
            self,
            name: str,
            columns: list,
            **kwargs,
    ):
        checkfirst = kwargs.pop("checkfirst", True)
        t = sa.Table(
            name, self.metadata,
            *columns,
            **kwargs,
        )
        t.create(
            bind=self.client,
            checkfirst=checkfirst,
        )
        return t

    def create_all(
            self,
            **kwargs,
    ):
        checkfirst = kwargs.get("checkfirst", True)
        self.metadata.create_all(
            self.client,
            checkfirst=checkfirst
        )

    def drop_all(self):
        pass


class DAO:

    def __init__(
            self,
            driver: str,
            host: str,
            port: int | str,
            user: str,
            password: str,
            name: str,
            **kwargs
    ):
        super().__init__()
        self._url = sa.URL.create(
            drivername=driver,
            host=host,
            port=port,
            username=user,
            password=password,
            database=name,
        )
        engine_kwargs = {
            "pool_pre_ping": True,
            "json_serializer": lambda value: json.dumps(
                value,
                ensure_ascii=False,
            ),
        }
        connect_args = self.parse_connect_args(**kwargs)
        if connect_args is not None:
            engine_kwargs["connect_args"] = connect_args
        self.client: sa.Engine = sa.create_engine(
            url=self._url,
            **engine_kwargs,
        )
        self.metadata: sa.MetaData = sa.MetaData()
        self.table = Table(
            engine=self.client,
            metadata=self.metadata,
        )

    def parse_connect_args(
            self,
            **kwargs,
    ):
        return None

    def select(self, *args, **kwargs):
        return sa.select(*args, **kwargs)

    def insert(self, *args, **kwargs):
        return sa.insert(*args, **kwargs)

    def update(self, *args, **kwargs):
        return sa.update(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return sa.delete(*args, **kwargs)

    def connect(self):
        return self.client.connect()

    @contextmanager
    def begin(
        self,
        tx: sa.Connection | None = None,
    ) -> Iterator[sa.Connection]:
        if tx is not None:
            yield tx
            return
        with self.client.begin() as tx_:
            yield tx_

    def execute(
            self,
            stmt,
            *args,
            tx: sa.Connection | None = None,
            **kwargs,
    ):
        if tx is not None:
            return tx.execute(stmt, *args, **kwargs)
        with self.client.begin() as conn:
            result = conn.execute(stmt, *args, **kwargs)
            if result.returns_rows:
                return result.freeze()()
            return result

    @classmethod
    def list_(
            cls,
            rows: sa.engine.CursorResult,
            handler=None,
    ):
        keys = rows.keys()
        ret = []
        for row in rows:
            row = handler(row) if handler else dict(zip(keys, row))
            ret.append(row)
        return ret

    @classmethod
    def tree_(
            cls,
            rows: list,
            pid: str | int = 0,
    ):
        ret = []
        dict_ = {}
        for row in rows:
            dict_[row["id"]] = row
        for k, v in dict_.items():
            p = v["pid"]
            if p in [str(pid), int(pid), ]:
                ret.append(v)
            else:
                if "children" not in dict_[p]:
                    dict_[p]["children"] = []
                dict_[p]["children"].append(v)
        return ret


class MySQL(DAO):

    def __init__(
            self,
            host="127.0.0.1",
            port=3306,
            user="root",
            password="root",
            name="default",
            driver="mysql+pymysql",
            **kwargs,
    ):
        super().__init__(
            driver=driver,
            host=host,
            port=port,
            user=user,
            password=password,
            name=name,
            **kwargs,
        )

    def insert(
            self,
            table: sa.Table,
            update: bool | None = None,
            expected: list | None = None,
    ):
        stmt = mysql_insert(table)
        if update:
            expected = expected or []
            on_update = {
                c.name: getattr(stmt.inserted, c.name)
                for c in stmt.inserted
                if c.name not in expected
            }
            if len(on_update) > 0:
                stmt = stmt.on_duplicate_key_update(on_update)
        elif update is False:
            stmt = stmt.prefix_with(" IGNORE")
        return stmt


def _pg_connect_args(**kwargs) -> dict:
    args = dict(kwargs.get("ssl_args") or {})
    args.update(kwargs.get("connect_args") or {})
    schema = str(kwargs.get("schema") or "").strip()
    if schema:
        identifier = '"' + schema.replace('"', '""') + '"'
        identifier = re.sub(r"([\\\s])", r"\\\1", identifier)
        options = str(args.get("options", os.getenv("PGOPTIONS")) or "").strip()
        args["options"] = f"{options} -csearch_path={identifier}".strip()
    return args


def _pg_insert(
        table: sa.Table,
        update: bool | None,
        expected: list[str] | None,
) -> sa.Insert:
    stmt = pg_insert(table)
    if update is False:
        return stmt.on_conflict_do_nothing()
    if update is True:
        if expected is None:
            expected = [column.key for column in table.columns if not column.primary_key]
        return stmt.on_conflict_do_update(
            index_elements=table.primary_key.columns,
            set_={name: stmt.excluded[name] for name in expected},
        )
    return stmt


class Postgres(DAO):

    def __init__(
            self,
            host="127.0.0.1",
            port=5432,
            user="postgres",
            password="postgres",
            name="postgres",
            driver="postgresql+psycopg2",
            **kwargs,
    ):
        super().__init__(
            driver=driver,
            host=host,
            port=port,
            user=user,
            password=password,
            name=name,
            **kwargs,
        )

    def parse_connect_args(self, **kwargs) -> dict | None:
        return _pg_connect_args(**kwargs) or None

    def insert(
            self,
            table: sa.Table,
            update: bool | None = None,
            expected: list[str] | None = None,
    ) -> sa.Insert:
        return _pg_insert(table, update, expected)


class KingbaseDialect(PGDialect_psycopg2):
    """仅在创建金仓引擎时加载 ksycopg2 及其类型适配器。"""

    name = "kingbase"
    driver = "ksycopg2"
    supports_statement_cache = True

    @classmethod
    def import_dbapi(cls) -> ModuleType:
        import ksycopg2
        return ksycopg2

    @property
    def _psycopg2_extensions(self) -> ModuleType:
        from ksycopg2 import extensions
        return extensions

    @property
    def _psycopg2_extras(self) -> ModuleType:
        from ksycopg2 import extras
        return extras


registry.register("kingbase.ksycopg2", __name__, "KingbaseDialect")


class Kingbase(DAO):

    @staticmethod
    def _get_server_version_info(
            connection: sa.Connection,
    ) -> tuple[int, ...]:
        version = connection.exec_driver_sql(
            "select current_setting('server_version')"
        ).scalar()
        parts = re.findall(r"\d+", str(version or ""))
        if not parts:
            raise AssertionError(
                f"Could not determine KingbaseES compatible version from '{version}'"
            )
        return tuple(int(part) for part in parts)

    def __init__(
            self,
            host="127.0.0.1",
            port=54321,
            user="root",
            password="root",
            name="kingbase",
            driver="kingbase+ksycopg2",
            **kwargs,
    ):
        super().__init__(
            host=host,
            port=port,
            user=user,
            password=password,
            name=name,
            driver=driver or "kingbase+ksycopg2",
            **kwargs,
        )
        self.client.dialect._get_server_version_info = (
            self._get_server_version_info
        )

    def parse_connect_args(self, **kwargs) -> dict:
        args = _pg_connect_args(**kwargs)
        options = str(args.get("options") or "").strip()
        # 避免金仓 Oracle 兼容模式将空字符串转为 NULL。
        args["options"] = f"{options} -cora_input_emptystr_isnull=off".strip()
        return args

    def insert(
            self,
            table: sa.Table,
            update: bool | None = None,
            expected: list[str] | None = None,
    ) -> sa.Insert:
        return _pg_insert(table, update, expected)
