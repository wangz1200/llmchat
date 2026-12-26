"""解析 XLSX 工作表、合并单元格和图片。"""

from __future__ import annotations

from collections import defaultdict
from html import escape
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING

from openpyxl import load_workbook

from .base import Parser

if TYPE_CHECKING:
    from openpyxl.worksheet.worksheet import Worksheet

    from app.shared.model import LLM


class Excel(Parser):

    """按工作簿顺序读取可见工作表、合并单元格及锚定图片。"""

    def _sheet(
            self,
            sheet: Worksheet,
            pictures: list[bytes],
    ) -> str:
        # 仅遍历有内容的单元格，避免末尾的空白格式撑大导出范围。
        rows = defaultdict(dict)
        for (row, column), cell in sheet._cells.items():
            if cell.value is not None:
                rows[row][column] = escape(str(cell.value)).replace("\n", "<br>")
        for image in sheet._images:
            anchor = image.anchor._from
            row, column = anchor.row + 1, anchor.col + 1
            # 合并区域只输出左上角单元格，图片也要随之移动。
            for region in sheet.merged_cells.ranges:
                if (
                    region.min_row <= row <= region.max_row and
                    region.min_col <= column <= region.max_col
                ):
                    row, column = region.min_row, region.min_col
                    break
            content = rows[row].get(column, "")
            rows[row][column] = f'{content}<img src="{len(pictures)}">'
            pictures.append(image._data())
        parts = [f"<h2>{escape(sheet.title)}</h2>"]
        if not rows:
            return "".join(parts)
        spans = {}
        covered = defaultdict(dict)
        for region in sheet.merged_cells.ranges:
            top, left = region.min_row, region.min_col
            if left not in rows.get(top, {}):
                continue
            spans[top, left] = (region.max_row - top + 1, region.max_col - left + 1)
            for row in range(top + 1, region.max_row + 1):
                covered[row][left] = region.max_col + 1
        first = min(min(cells) for cells in rows.values())
        width = max(
            col + spans.get((row, col), (1, 1))[1]
            for row, cells in rows.items()
            for col in cells
        )
        parts.append("<table><tbody>")
        for row in sorted(rows.keys() | covered.keys()):
            parts.append("<tr>")
            cursor = first
            for col in sorted(rows[row].keys() | covered[row].keys()):
                if col > cursor:
                    parts.append(self._cell_html("td", "", 1, col - cursor))
                if col in covered[row]:
                    cursor = covered[row][col]
                    continue
                height, span = spans.get((row, col), (1, 1))
                parts.append(self._cell_html("td", rows[row][col], height, span))
                cursor = col + span
            if cursor < width:
                parts.append(self._cell_html("td", "", 1, width - cursor))
            parts.append("</tr>")
        parts.append("</tbody></table>")
        return "".join(parts)

    def to_html(
            self,
            file_path: str | Path,
            vlm: str | LLM | None = "",
            base_url: str = "",
    ) -> str:
        """手动同步时按工作表导出 XLSX，保留公式原文。"""
        path = Path(file_path)
        if path.suffix.lower() != ".xlsx":
            raise ValueError("仅支持 XLSX 工作簿")
        model = self._model(vlm)
        pictures = []
        workbook = load_workbook(path, keep_links=False)
        try:
            body = "\n".join(
                self._sheet(sheet, pictures)
                for sheet in workbook.worksheets
                if sheet.sheet_state == "visible"
            )
        finally:
            workbook.close()
        soup = self._document(path, body)
        self._prepare_assets(path.parent)
        numbers = count(1)
        for image in soup.find_all("img"):
            self._save_image(image, pictures[int(image["src"])], model, path.parent, numbers)
        return self._save_html(path, soup, base_url)
