from __future__ import annotations

import json
from contextlib import contextmanager
import os
import re
from typing import Iterator
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import insert as mysql_insert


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

    def parse_connect_args(self, **kwargs):
        args = dict(kwargs.get("ssl_args", {}) or {})
        args.update(kwargs.get("connect_args", {}) or {})
        schema = str(kwargs.get("schema") or "").strip()
        if schema:
            identifier = '"' + schema.replace('"', '""') + '"'
            identifier = re.sub(r"([\\\s])", r"\\\1", identifier)
            options = str(args.get("options", os.getenv("PGOPTIONS")) or "").strip()
            args["options"] = f"{options} -csearch_path={identifier}".strip()
        return args or None

    def insert(
            self,
            table: sa.Table,
            update: bool | None = None,
            expected: list | None = None,
    ):
        """
        PostgreSQL INSERT 语句构建器

        Args:
            update: True 表示 ON CONFLICT DO UPDATE (upsert),
                    False 表示 ON CONFLICT DO NOTHING,
                    None 表示普通 INSERT
            expected: upsert 时指定要更新的列，None 则更新所有列（除主键）
        """
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        stmt = pg_insert(table)
        if update is True:
            # upsert: ON CONFLICT DO UPDATE
            if expected is None:
                # 更新所有列（除主键）
                update_dict = {c.name: c for c in stmt.excluded if not c.primary_key}
            else:
                update_dict = {c: stmt.excluded[c] for c in expected}
            stmt = stmt.on_conflict_do_update(index_elements=table.primary_key.columns, set_=update_dict)
        elif update is False:
            # ON CONFLICT DO NOTHING
            stmt = stmt.on_conflict_do_nothing()
        return stmt


class Kingbase(Postgres):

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
            driver="postgresql+psycopg2",
            **kwargs,
    ):
        super().__init__(
            host=host,
            port=port,
            user=user,
            password=password,
            name=name,
            driver=driver or "postgresql+psycopg2",
            **kwargs,
        )
        self.client.dialect._get_server_version_info = (
            self._get_server_version_info
        )

    def parse_connect_args(self, **kwargs):
        args = super().parse_connect_args(**kwargs) or {}
        options = [str(args.get("options", "") or "").strip()]
        # Kingbase Oracle compatibility mode otherwise converts '' to NULL,
        # which breaks NOT NULL text columns whose application default is ''.
        options.append("-cora_input_emptystr_isnull=off")
        args["options"] = " ".join(
            option
            for option in options
            if option
        )
        return args or None
