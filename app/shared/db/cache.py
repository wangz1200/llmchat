from __future__ import annotations

import json
import redis as redis_

from app.shared.util import util


__all__ = (
    "Cache",
    "Redis",
)


class Cache:

    def __init__(
            self,
            *args,
            **kwargs,
    ):
        self.client = None


class Redis(Cache):

    def __init__(
            self,
            host: str = "127.0.0.1",
            port: int = 6379,
            password: str = "",
            db: int = 0,
            **kwargs,
    ):
        super().__init__()
        self.client = redis_.Redis(
            host=host,
            port=port,
            password=password,
            db=db,
        )

    def push(
            self,
            data: dict,
            name: str = "default"
    ):
        self.client.lpush(
            name,
            json.dumps(
                data,
                ensure_ascii=False,
            )
        )

    def pop(
            self,
            names: str | list[str] = "default",
            timeout: int | None = None,
    ):
        names = util.list_(names)
        res = self.client.brpop(
            keys=names,
            timeout=timeout,
        )
        return res

