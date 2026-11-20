from __future__ import annotations

from pathlib import Path

from app.state import State
from .base import *


class ReportService:

    TEMPLATE_EXT = ".md"
    TEMPLATE_DIR = (
        "report",
        "template",
    )
    REPORT_EXT = ".docx"
    REPORT_DIR = (
        "report",
        "output",
    )

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: ReportStore | None = None
        if state is not None:
            self.init(
                state=state,
            )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = ReportStore(
            state=self.state,
        )

    def make_path(
            self,
            template_id: str | int,
    ) -> Path:
        return Path(
            self.state.public_dir,
            *self.TEMPLATE_DIR,
            f"{template_id}{self.TEMPLATE_EXT}",
        )

    def relative_path(
            self,
            file_path: str | Path,
    ) -> str:
        return Path(
            "public",
            *self.TEMPLATE_DIR,
            Path(file_path).name,
        ).as_posix()

    def make_report_path(
            self,
            report_id: str | int,
    ) -> Path:
        return Path(
            self.state.public_dir,
            *self.REPORT_DIR,
            f"{report_id}{self.REPORT_EXT}",
        )

    def relative_report_path(
            self,
            file_path: str | Path,
    ) -> str:
        return Path(
            "public",
            *self.REPORT_DIR,
            Path(file_path).name,
        ).as_posix()

    def save(
            self,
            file_path: str | Path,
            content: bytes,
    ) -> None:
        file_path = Path(file_path)
        file_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        with file_path.open(mode="wb") as file:
            file.write(content)

    def delete_template(
            self,
            template_id: str | int,
    ) -> None:
        rows = self.store.query_report_template_from_dao(
            template_id=template_id,
        )
        self.store.delete_report_template_from_dao(
            template_id=template_id,
        )
        for row in rows:
            self.delete_template_file(
                path=row.get("template_path"),
            )

    def delete_template_file(
            self,
            path: str | Path | None,
    ) -> None:
        name = Path(str(path or "").strip()).name
        if not name:
            return
        (self.state.public_dir.joinpath(*self.TEMPLATE_DIR) / name).unlink(
            missing_ok=True,
        )


__all__ = (
    "ReportService",
)
