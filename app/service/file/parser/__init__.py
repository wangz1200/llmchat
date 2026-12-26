"""按阅读顺序将文字、表格和图片还原为 HTML。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .base import (
    HAS_OFFICE,
    HTML_STYLE,
    IMAGE_DPI,
    IMAGE_MAX_BYTES,
    IMAGE_MAX_EDGE,
    SKIPPED,
    UNREADABLE,
    Parser,
)
from .excel import Excel
from .pdf import PDF, VLM_MIN_EDGE, _LayoutElement, _PageLayout, _Region
from .powerpoint import HAS_PPTX, PowerPoint
from .word import Word, WordDocument, _WordNumbering

if TYPE_CHECKING:
    from app.shared.model import LLM
    from app.state import State

SERVER_BASE_URL = "http://<#|SERVER_BASE_URL|#>"
FILE_PARSERS: dict[str, type[Parser]] = {
    "docx": Word,
    "pptx": PowerPoint,
    "pdf": PDF,
    "xlsx": Excel,
}


def parse_file(
        file_path: str | Path,
        state: State | None = None,
        vlm: str | LLM | None = "",
        rebuild: bool = True,
        base_url: str = "",
) -> Path:
    """手动同步和后台任务共用的解析入口，返回同级 HTML 路径。"""
    path = Path(file_path)
    parser = FILE_PARSERS.get(path.suffix.lower().lstrip("."))
    if parser is None:
        raise ValueError(f"不支持的文件格式: {path.name}")
    html_path = path.with_suffix(".html")
    if (
        not rebuild and
        html_path.is_file()
    ):
        return html_path
    if not path.is_file():
        raise FileNotFoundError(path)
    parser(state).to_html(
        file_path=path,
        vlm=vlm,
        base_url=base_url,
    )
    return html_path


__all__ = (
    "Parser",
    "Word",
    "Excel",
    "PowerPoint",
    "PDF",
    "FILE_PARSERS",
    "SERVER_BASE_URL",
    "parse_file",
    "HAS_OFFICE",
    "HAS_PPTX",
    "HTML_STYLE",
    "IMAGE_DPI",
    "IMAGE_MAX_BYTES",
    "IMAGE_MAX_EDGE",
    "VLM_MIN_EDGE",
    "SKIPPED",
    "UNREADABLE",
)
