from pathlib import Path
from typing import Any
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

import openpyxl
import pymupdf
from PIL import Image
from pptx import Presentation


FILE_META_SCHEMA_VERSION = 1


def current_file_meta(file: dict[str, Any]) -> dict[str, Any] | None:
    meta = file.get("file_meta")
    if not isinstance(meta, dict) or meta.get("schema_version") != FILE_META_SCHEMA_VERSION:
        return None
    file_md5 = file.get("file_md5") or ""
    if file_md5 and meta.get("source_md5") != file_md5.lower():
        return None
    return meta


def extract_format_meta(
        file_path: str | Path,
) -> dict[str, Any]:
    """从原件读取该文件格式的结构信息。"""
    file_path = Path(file_path)
    ext = file_path.suffix.lower()
    match ext:
        case ".xlsx":
            workbook = openpyxl.load_workbook(
                filename=file_path, 
                read_only=True,
                keep_links=False,
            )
            try:
                chart_names = {
                    sheet.title for sheet in workbook.chartsheets
                }
                return {"sheets": [
                    {
                        "name": name,
                        "kind": "chartsheet" if name in chart_names else "worksheet",
                        "state": workbook[name].sheet_state,
                    }
                    for name in workbook.sheetnames
                ]}
            finally:
                workbook.close()
        case ".docx":
            saved_page_count = None
            with ZipFile(file_path) as archive:
                body = fromstring(archive.read("word/document.xml")).find("{*}body")
                if body is None:
                    raise ValueError("DOCX 缺少文档正文")
                if "docProps/app.xml" in archive.namelist():
                    properties = fromstring(archive.read("docProps/app.xml"))
                    pages = properties.findtext("{*}Pages", "").strip()
                    if pages.isdecimal():
                        saved_page_count = int(pages) or None
            return {
                "paragraph_count": len(body.findall("{*}p")),
                "table_count": len(body.findall("{*}tbl")),
                "saved_page_count": saved_page_count,
            }
        case ".pdf":
            with pymupdf.open(file_path) as document:
                if document.needs_pass:
                    raise ValueError("PDF 需要密码")
                return {"page_count": document.page_count}
        case ".pptx":
            presentation = Presentation(str(file_path))
            slides = []
            for slide in presentation.slides:
                title = slide.shapes.title
                slides.append({
                    "title": (title.text.strip() or None) if title is not None else None,
                    "visible": slide.element.get("show") not in ("0", "false"),
                })
            return {"slides": slides}
        case ".txt" | ".md" | ".markdown":
            with file_path.open(encoding="utf-8-sig") as source:
                return {"line_count": sum(1 for _ in source)}
        case ".jpg" | ".jpeg" | ".png":
            with Image.open(file_path) as image:
                return {"width_px": image.width, "height_px": image.height}
        case _:
            raise ValueError(f"不支持提取元数据的文件格式: {ext or file_path.name}")
