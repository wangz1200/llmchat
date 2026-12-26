"""解析 DOCX 正文、自动编号、图形和表格。"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from html import escape
from io import BytesIO
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pymupdf
from docx import Document as WordDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from PIL import Image

from .base import HAS_OFFICE, Parser

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument
    from docx.oxml.table import CT_Tc
    from lxml.etree import _Element

    from app.shared.model import LLM

if HAS_OFFICE:
    from office2pdf import convert_path


class _WordNumbering:

    """按文档中的 numId 独立计数，正文、标题和表格共用同一套序列。"""

    def __init__(
            self,
            source: DocxDocument,
    ) -> None:
        self._levels: dict[int, dict[int, _Element]] = {}
        self._starts: dict[tuple[int, int], int] = {}
        self._counts: dict[int, dict[int, int]] = defaultdict(dict)
        self._styles: dict[str | None, tuple[int, int]] = {}
        root = next((
            rel.target_part.element
            for rel in source.part.rels.values()
            if rel.reltype == RT.NUMBERING
        ), None)
        if root is None:
            return
        definitions = {
            int(item.get(qn("w:abstractNumId"))): {
                int(level.get(qn("w:ilvl"))): level
                for level in item.findall(qn("w:lvl"))
            }
            for item in root.findall(qn("w:abstractNum"))
        }
        for num in root.num_lst:
            levels = definitions.get(num.abstractNumId.val, {}).copy()
            for override in num.lvlOverride_lst:
                level = override.find(qn("w:lvl"))
                if level is not None:
                    levels[override.ilvl] = level
                if override.startOverride is not None:
                    self._starts[num.numId, override.ilvl] = override.startOverride.val
            self._levels[num.numId] = levels
            for index, level in levels.items():
                self._starts.setdefault((num.numId, index), int(self._value(level, "start", "0")))

    def _value(
            self,
            level: _Element,
            name: str,
            default: str = "",
    ) -> str:
        node = level.find(qn(f"w:{name}"))
        if node is None:
            return default
        return node.get(qn("w:val"), default)

    def _style_number(
            self,
            paragraph: Paragraph,
    ) -> tuple[int, int]:
        """样式引用编号时，由编号定义中的 pStyle 指定标题层级。"""
        style = paragraph.style
        seen = set()
        while (
            style is not None and
            style.style_id not in seen
        ):
            seen.add(style.style_id)
            props = style.element.pPr
            if (
                props is not None and
                props.numPr is not None and
                props.numPr.numId is not None
            ):
                num_id = props.numPr.numId.val
                for index, level in self._levels.get(num_id, {}).items():
                    if self._value(level, "pStyle") in seen:
                        return num_id, index
                return num_id, 0
            style = style.base_style
        return 0, 0

    def _format(
            self,
            value: int,
            fmt: str,
    ) -> str:
        if fmt == "decimalZero":
            return f"{value:02d}"
        if value <= 0:
            return str(value)
        if (
            fmt in {"chineseCounting", "chineseCountingThousand", "japaneseCounting"} and
            value < 10000
        ):
            text = ""
            for power, digit in enumerate(reversed(str(value))):
                if digit != "0":
                    text = "零一二三四五六七八九"[int(digit)] + ("", "十", "百", "千")[power] + text
                elif text and not text.startswith("零"):
                    text = "零" + text
            return re.sub("^一十", "十", text)
        if fmt == "decimalEnclosedCircle" and value <= 20:
            return chr(ord("①") + value - 1)
        if fmt in {"upperLetter", "lowerLetter"} and value <= 780:
            repeat, index = divmod(value - 1, 26)
            letter = chr(ord("A") + index)
            if fmt == "lowerLetter":
                letter = letter.lower()
            return letter * (repeat + 1)
        if fmt in {"upperRoman", "lowerRoman"} and value < 4000:
            text = ""
            for unit, symbol in (
                (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
                (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
            ):
                times, value = divmod(value, unit)
                text += symbol * times
            if fmt == "lowerRoman":
                return text.lower()
            return text
        return str(value)

    def label(
            self,
            paragraph: Paragraph,
    ) -> tuple[str, str]:
        """返回段落的列表标签和可直接提取的编号文字。"""
        if not self._levels:
            return "p", ""
        style_id = paragraph._p.style
        if style_id not in self._styles:
            self._styles[style_id] = self._style_number(paragraph)
        num_id, index = self._styles[style_id]
        props = paragraph._p.pPr
        if props is not None and props.numPr is not None:
            num = props.numPr
            if num.numId is not None:
                num_id = num.numId.val
            if num.ilvl is not None:
                index = num.ilvl.val
        levels = self._levels.get(num_id)
        if (
            not num_id or
            not levels or
            index not in levels
        ):
            return "p", ""
        level = levels[index]
        counts = self._counts[num_id]
        # lvlRestart 从 1 开始，0 表示上级变化时仍连续编号。
        for child in list(counts):
            if (
                child > index and
                int(self._value(levels[child], "lvlRestart", str(child))) > index
            ):
                del counts[child]
        counts[index] = counts.get(index, self._starts[num_id, index] - 1) + 1
        fmt = self._value(level, "numFmt")
        if fmt == "bullet":
            return "ul", ""
        if fmt == "none":
            return "p", ""
        legal = level.find(qn("w:isLgl"))
        def _replace(match: re.Match[str]) -> str:
            ref = int(match[1]) - 1
            if ref > index or ref not in levels:
                return ""
            value = counts.get(ref, self._starts[num_id, ref])
            if (
                legal is not None and
                legal.get(qn("w:val")) not in {"0", "false", "off"}
            ):
                return str(value)
            return self._format(value, self._value(levels[ref], "numFmt"))
        label = re.sub(r"%([1-9])", _replace, self._value(level, "lvlText"))
        if label and self._value(level, "suff") != "nothing":
            label += " "
        return "ol", label


class Word(Parser):

    """按 DOCX 正文和单元格中的原始顺序读取段落、表格与图形。"""

    IMAGE_SHAPES = ".//wp:inline[.//a:blip] | .//wp:anchor[.//a:blip]"

    def _overlay_images(
            self,
            source: DocxDocument,
            path: Path,
    ) -> None:
        """按像素内容定位排版后的图片，将叠加文字和标注一起裁出。"""
        body = source.element.body
        if not body.xpath(
            ".//w:txbxContent//w:t[normalize-space()] | .//wp:anchor[@behindDoc='1' or @behindDoc='true']"
        ):
            return
        shapes = defaultdict(deque)
        for shape in body.xpath(self.IMAGE_SHAPES):
            for ref in shape.xpath(".//a:blip/@r:embed"):
                part = source.part.related_parts[ref]
                if part.content_type not in {"image/png", "image/jpeg", "image/gif", "image/bmp", "image/tiff"}:
                    continue
                with Image.open(BytesIO(part.blob)) as image:
                    rgb = image.convert("RGB")
                    pixels = pymupdf.Pixmap(pymupdf.csRGB, *rgb.size, rgb.tobytes(), False)
                    shapes[pixels.digest].append(shape)
        if not shapes:
            return
        if not HAS_OFFICE:
            raise ModuleNotFoundError("合成 Word 图片标注需要安装 office2pdf-python")
        with pymupdf.open(
            stream=convert_path(path).pdf,
            filetype="pdf",
        ) as pdf:
            for page in pdf:
                boxes = defaultdict(pymupdf.Rect)
                for image in page.get_image_info(hashes=True):
                    matches = shapes.get(image["digest"])
                    if matches:
                        boxes[matches.popleft()].include_rect(image["bbox"])
                if not boxes:
                    continue
                blocks = [
                    (pymupdf.Rect(block[:4]), "".join(block[4].split()))
                    for block in page.get_text(
                        "blocks",
                        flags=pymupdf.TEXTFLAGS_TEXT,
                    )
                    if block[4].strip()
                ]
                labels = [
                    rect
                    for rect, _ in blocks
                ]
                for shape, box in boxes.items():
                    if not box.intersects(page.rect):
                        continue
                    area = self._with_labels(
                        box,
                        labels,
                        page.rect,
                    )
                    # 同段浮动文本框有时与图边界间隔几毫米，只补入能核对原文的标注。
                    text = "".join(shape.xpath("ancestor::w:p[1]//w:txbxContent//w:t/text()"))
                    text = "".join(text.split())
                    for rect, label in blocks:
                        if (
                            label in text and
                            box.y0 <= rect.y0 <= rect.y1 <= box.y1 and
                            max(
                                rect.x0 - box.x1,
                                box.x0 - rect.x1,
                            ) <= page.rect.width * 0.04
                        ):
                            area.include_rect(rect)
                    png = self._page_png(
                        page,
                        area,
                        dpi=216,
                    )
                    picture = source.part.new_pic_inline(
                        BytesIO(png),
                        int(area.width * 12700),
                        int(area.height * 12700),
                    )
                    picture.replace(
                        picture.docPr,
                        shape.find(qn("wp:docPr")),
                    )
                    drawing = shape.getparent()
                    drawing.replace(
                        shape,
                        picture,
                    )
                    choice = drawing.getparent()
                    if choice.tag.endswith("}Choice"):
                        alternate = choice.getparent()
                        alternate.getparent().replace(
                            alternate,
                            drawing,
                        )

    def _drawing(
            self,
            node: _Element,
    ) -> str:
        """读取图片关系和图框尺寸，包含浮动图片、文本框和旧式 VML 图形。"""
        props = next(node.iter(qn("wp:docPr")), None)
        label = ""
        if props is not None:
            label = props.get("descr") or props.get("title") or ""
        extent = next(node.iter(qn("wp:extent")), None)
        size = ""
        if extent is not None:
            width = int(extent.get("cx")) / 6350
            height = int(extent.get("cy")) / 6350
            size = f' data-size="{round(width)},{round(height)}"'
        parts = []
        for element in node.iter():
            if element.tag == qn("a:blip"):
                ref = element.get(qn("r:embed"))
            elif element.tag == "{urn:schemas-microsoft-com:vml}imagedata":
                ref = element.get(qn("r:id"))
            elif element.tag == qn("w:txbxContent"):
                for paragraph in element.iter(qn("w:p")):
                    text = "".join(item.text or "" for item in paragraph.iter(qn("w:t")))
                    if text.strip():
                        parts.append(f"<span>{escape(text)}</span>")
                continue
            else:
                continue
            if ref:
                parts.append(f'<img src="{escape(ref)}" alt="{escape(label)}"{size}>')
        return "".join(parts)

    def _inline(
            self,
            node: _Element,
            paragraph: Paragraph,
    ) -> str:
        """按 XML 中的实际顺序输出文字与图片，每组兼容内容只读一个版本。"""
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"pPr", "rPr", "sdtPr", "del", "moveFrom", "instrText"}:
            return ""
        if tag == "t":
            return escape(node.text or "")
        if tag in {"br", "cr"}:
            return "<br>"
        if tag == "tab":
            return "&#9;"
        if tag == "noBreakHyphen":
            return "‑"
        if tag == "AlternateContent":
            return self._inline(node[0], paragraph)
        if tag in {"drawing", "pict", "object"}:
            return self._drawing(node)
        content = "".join(self._inline(child, paragraph) for child in node)
        if not content:
            return ""
        if node.tag == qn("w:r"):
            font = Run(node, paragraph).font
            for enabled, mark in (
                (font.bold, "strong"),
                (font.italic, "em"),
                (font.underline, "u"),
                (font.strike, "s"),
                (font.superscript, "sup"),
                (font.subscript, "sub"),
            ):
                if enabled:
                    content = f"<{mark}>{content}</{mark}>"
        elif node.tag == qn("w:hyperlink"):
            rel = paragraph.part.rels.get(node.get(qn("r:id")))
            if (
                rel is not None and
                rel.is_external and
                urlsplit(rel.target_ref).scheme in {"http", "https", "mailto"}
            ):
                return f'<a href="{escape(rel.target_ref)}">{content}</a>'
        return content

    def _paragraph_tag(
            self,
            paragraph: Paragraph,
            default: str,
    ) -> str:
        style = paragraph.style
        name = (
            style.name.lower() if style is not None else ""
        )
        if name in {"title", "标题"}:
            return "h1"
        match = re.fullmatch(r"(?:heading|标题)\s*([1-9])", name)
        if match:
            return f"h{min(6, int(match[1]))}"
        level = paragraph._p.xpath("./w:pPr/w:outlineLvl/@w:val")
        if (
            level and
            int(level[0]) < 9
        ):
            return f"h{min(6, int(level[0]) + 1)}"
        return default

    def _row_spans(
            self,
            table: Table,
    ) -> dict[CT_Tc, int]:
        """自下而上按起始列和跨列数匹配纵向合并，遇到不同网格即结束。"""
        spans = {}
        below = {}
        for row in reversed(list(table.rows)):
            current = {}
            column = row.grid_cols_before
            for cell in row._tr.tc_lst:
                key = (column, cell.grid_span)
                if cell.vMerge == "continue":
                    current[key] = below.get(key, 0) + 1
                elif cell.vMerge == "restart":
                    spans[cell] = below.get(key, 0) + 1
                column += cell.grid_span
            below = current
        return spans

    def _table_html(
            self,
            table: Table,
            source: DocxDocument,
            numbering: _WordNumbering,
    ) -> str:
        """按底层单元格读取，合并区域只写一次，保留嵌套表格。"""
        parts = ["<table><tbody>"]
        spans = self._row_spans(table)
        for row in table.rows:
            parts.append("<tr>")
            tag = (
                "th" if row._tr.xpath("./w:trPr/w:tblHeader") else "td"
            )
            if row.grid_cols_before:
                parts.append(self._cell_html(tag, "", 1, row.grid_cols_before))
            for cell in row._tr.tc_lst:
                if cell.vMerge == "continue":
                    continue
                body = self._blocks(cell, source, numbering)
                parts.append(self._cell_html(tag, body, spans.get(cell, 1), cell.grid_span))
            if row.grid_cols_after:
                parts.append(self._cell_html(tag, "", 1, row.grid_cols_after))
            parts.append("</tr>")
        parts.append("</tbody></table>")
        return "".join(parts)

    def _blocks(
            self,
            parent: _Element,
            source: DocxDocument,
            numbering: _WordNumbering,
    ) -> str:
        parts = []
        listing = ""
        for node in parent:
            if node.tag == qn("w:p"):
                paragraph = Paragraph(node, source)
                default, label = numbering.label(paragraph)
                tag = self._paragraph_tag(paragraph, default)
                content = escape(label) + self._inline(node, paragraph)
                if not content.strip():
                    continue
                if listing != tag:
                    if listing:
                        parts.append(f"</{listing}>")
                        listing = ""
                    if tag in {"ol", "ul"}:
                        listing = tag
                        # 编号已写入正文，关闭浏览器自动编号，避免重复显示。
                        parts.append(
                            '<ol style="list-style: none">' if listing == "ol" else "<ul>"
                        )
                if listing:
                    tag = "li"
                elif re.fullmatch(r"<img [^>]*>", content):
                    tag = "figure"
                parts.append(f"<{tag}>{content}</{tag}>")
                continue
            if listing:
                parts.append(f"</{listing}>")
                listing = ""
            if node.tag == qn("w:tbl"):
                parts.append(self._table_html(Table(node, source), source, numbering))
            elif node.tag in {qn("w:sdt"), qn("w:sdtContent"), qn("w:customXml"), qn("w:ins")}:
                parts.append(self._blocks(node, source, numbering))
        if listing:
            parts.append(f"</{listing}>")
        return "\n".join(parts)

    def to_html(
            self,
            file_path: str | Path,
            vlm: str | LLM | None = "",
            base_url: str = "",
    ) -> str:
        """直接从 DOCX 导出正文、表格和图片。"""
        path = Path(file_path)
        if path.suffix.lower() != ".docx":
            raise ValueError("仅支持 DOCX 文档")
        model = self._model(vlm)
        source = WordDocument(path)
        self._overlay_images(source, path)
        body = self._blocks(source.element.body, source, _WordNumbering(source))
        soup = self._document(path, body)
        self._prepare_assets(path.parent)
        numbers = count(1)
        for image in soup.find_all("img"):
            part = source.part.related_parts[image["src"]]
            data = part.blob
            size = image.attrs.pop("data-size", "")
            if part.content_type.lower().endswith(("emf", "wmf")):
                hint = None
                if size:
                    width, height = map(int, size.split(","))
                    hint = (width, height)
                data = self._render_metafile(data, hint)
            self._save_image(image, data, model, path.parent, numbers)
        return self._save_html(path, soup, base_url)
