from __future__ import annotations

import shutil
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import sqlalchemy as sa

from app import shared
from app.state import State
from .base import (
    FileStore,
)
from .helper import ParseFile, SyncFile


class FileService:

    @staticmethod
    def _absolute_http_url(url: str, base_url: str = "") -> str:
        value = str(url or "").strip()
        if not value:
            raise ValueError("图片 URL 不能为空")
        parsed = urlsplit(value)
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            return value
        base = str(base_url or "").strip().rstrip("/")
        base_parsed = urlsplit(base)
        if (
                base_parsed.scheme.lower() not in {"http", "https"}
                or not base_parsed.netloc
        ):
            raise ValueError(
                f"缺少有效的 HTTP 服务根地址，无法补全图片 URL: {value}"
            )
        result = urljoin(f"{base}/", value.replace("\\", "/"))
        result_parsed = urlsplit(result)
        if (
                result_parsed.scheme.lower() not in {"http", "https"}
                or not result_parsed.netloc
        ):
            raise ValueError(f"图片 URL 不是有效的 HTTP 地址: {result}")
        return result

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: FileStore | None = None
        self.parse_file: ParseFile | None = None
        self.sync_file: SyncFile | None = None
        if state is not None:
            self.init(
                state=state,
            )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = FileStore(
            state=self.state,
        )
        self.parse_file = ParseFile(
            state=self.state,
        )
        self.sync_file = SyncFile(
            state=self.state,
        )

    @staticmethod
    def _int_ids_expr(
            ids: str | int | list[str | int],
            field: str,
    ) -> str | None:
        values = []
        for id_ in shared.util.list_(ids):
            try:
                values.append(str(int(id_)))
            except (TypeError, ValueError):
                continue
        if not values:
            return None
        return f"{field} IN [{','.join(values)}]"

    def make_path(self, file_id: str | int, ext: str) -> Path:
        return Path(
            self.state.file_dir,
            str(file_id),
            f"{file_id}.{ext.replace('.', '')}",
        )

    def delete_file(
            self,
            file_id,
            tx: sa.Connection | None = None,
            vector: str = "default",
    ) -> None:
        """删除文件记录、切片及本地文件。"""
        ids = shared.util.list_(file_id)
        if not ids:
            raise ValueError("file_id 不能为空")
        self.store.delete_file_chunk_from_vector(file_id=ids, vector=vector)
        with self.state.dao.begin(tx=tx) as tx_:
            self.store.delete_file_chunk_from_dao(file_id=ids, tx=tx_)
            self.store.delete_file_from_dao(file_id=ids, tx=tx_)
        for value in ids:
            shutil.rmtree(Path(self.state.file_dir, str(value)), ignore_errors=True)

    def save(
            self,
            file_path: str | Path,
            content: bytes,
    ) -> None:
        file_path = Path(file_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        with file_path.open(mode="wb") as file:
            file.write(content)
