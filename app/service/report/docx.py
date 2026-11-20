"""报告 Word 文档样式后处理。"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


def _set_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in (
        "top",
        "left",
        "bottom",
        "right",
        "insideH",
        "insideV",
    ):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "808080")
        borders.append(element)
    tbl_pr.append(borders)


def _text_weight(text: str) -> int:
    return sum(2 if ord(char) > 127 else 1 for char in text)


def _fit_table(
        table,
        available: int,
) -> None:
    """按内容长度分配列宽，并让表头跨页重复。"""
    columns = len(table.columns)
    if not columns:
        return
    weights = []
    for index in range(columns):
        values = [
            _text_weight(row.cells[index].text.strip())
            for row in table.rows[:8]
        ] or [4]
        average = sum(values) / len(values)
        weights.append(max(4.0, min(average, 40.0)))
    total = sum(weights) or 1
    table.autofit = False
    assigned = 0
    for index, column in enumerate(table.columns):
        width = int(available * weights[index] / total)
        column.width = width
        for row in table.rows:
            row.cells[index].width = width
        assigned += width
    tbl_pr = table._tbl.tblPr
    width = tbl_pr.find(qn("w:tblW"))
    if width is None:
        width = OxmlElement("w:tblW")
        tbl_pr.append(width)
    width.set(qn("w:type"), "dxa")
    width.set(qn("w:w"), str(int(assigned / 635)))
    if table.rows:
        header = table.rows[0]._tr.get_or_add_trPr()
        if header.find(qn("w:tblHeader")) is None:
            header.append(OxmlElement("w:tblHeader"))
    for row in table.rows:
        props = row._tr.get_or_add_trPr()
        if props.find(qn("w:cantSplit")) is None:
            props.append(OxmlElement("w:cantSplit"))


def apply_report_style(
        path: str | Path,
) -> None:
    """为 Markdown 转换出的 Word 补充表格、对齐等版式。"""
    path = Path(path)
    if not path.is_file():
        return
    document = Document(str(path))
    section = document.sections[0]
    available = int(
        section.page_width
        - section.left_margin
        - section.right_margin
    )

    for table in document.tables:
        try:
            table.style = document.styles["Table Grid"]
        except KeyError:
            _set_table_borders(table)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _fit_table(table, available)
        if table.rows:
            for cell in table.rows[0].cells:
                for paragraph in cell.paragraphs:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    for run in paragraph.runs:
                        run.bold = True

    for paragraph in document.paragraphs:
        if paragraph.style.name in (
            "Body Text",
            "First Paragraph",
            "Compact",
        ):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    document.save(str(path))


__all__ = ("apply_report_style",)
