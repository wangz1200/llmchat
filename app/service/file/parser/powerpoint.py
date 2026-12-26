"""按幻灯片顺序解析 PPTX 文字、图片和表格。"""

from __future__ import annotations

from html import escape
from importlib.util import find_spec
from io import BytesIO
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

import pymupdf
from PIL import Image, ImageStat

from .base import HAS_OFFICE, SKIPPED, Parser

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel
    from pptx.shapes.base import BaseShape
    from pptx.shapes.shapetree import GroupShapes, LayoutShapes, SlideShapes
    from pptx.slide import Slide
    from pptx.table import Table as SlideTable
    from pptx.text.text import TextFrame

    from app.shared.model import LLM

if HAS_OFFICE:
    from office2pdf import ConvertOptions, convert_path

HAS_PPTX = find_spec("pptx") is not None
if HAS_PPTX:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.oxml import parse_xml


class PowerPoint(Parser):

    """按幻灯片顺序导出原生文字、表格和带标注的图片。"""

    def _render(
            self,
            path: Path,
            slide_count: int,
    ) -> Iterator[Image.Image]:
        """在内存中逐页渲染，用于裁取图表和图中标注。"""
        options = ConvertOptions(include_hidden_slides=True)
        with pymupdf.open(
            stream=convert_path(path, options).pdf,
            filetype="pdf",
        ) as pdf:
            if len(pdf) != slide_count:
                raise ValueError(f"幻灯片共 {slide_count} 页，实际渲染 {len(pdf)} 页")
            for page in pdf:
                scale = 1920 / max(page.rect.width, page.rect.height)
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
                yield Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    def _shapes(
            self,
            shapes: SlideShapes | GroupShapes | LayoutShapes,
            transform: pymupdf.Matrix,
    ) -> Iterator[tuple[pymupdf.Rect, BaseShape]]:
        """将嵌套组合的局部坐标换算为原页像素，保留旋转和镜像。"""
        for shape in shapes:
            if shape._element.xpath("./*/p:cNvPr[@hidden='1' or @hidden='true']"):
                continue
            x, y = shape.left or 0, shape.top or 0
            width, height = shape.width or 0, shape.height or 0
            cx, cy = x + width / 2, y + height / 2
            matrix = pymupdf.Matrix(1, 1).pretranslate(cx, cy).prerotate(shape.rotation)
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                group = shape._element.xfrm
                sx = width / (group.chExt.cx or 1)
                sy = height / (group.chExt.cy or 1)
                matrix.prescale(
                    -sx if group.flipH else sx,
                    -sy if group.flipV else sy,
                )
                matrix.pretranslate(
                    -group.chOff.x - group.chExt.cx / 2,
                    -group.chOff.y - group.chExt.cy / 2,
                )
                yield from self._shapes(shape.shapes, matrix * transform)
                continue
            matrix.pretranslate(-cx, -cy)
            box = pymupdf.Rect(x, y, x + width, y + height) * (matrix * transform)
            yield box, shape

    def _text(
            self,
            frame: TextFrame,
            tag: str = "p",
    ) -> str:
        """从原文提取段落、软换行、字段和上下标。"""
        paragraphs = []
        for paragraph in frame.paragraphs:
            if not paragraph.text.strip():
                continue
            parts = []
            for run in paragraph._p.content_children:
                if run.tag.endswith("}br"):
                    parts.append("<br>")
                    continue
                text = escape(run.text or "")
                baseline = run.xpath("./a:rPr/@baseline")
                if (
                    baseline and
                    (offset := int(baseline[0]))
                ):
                    mark = (
                        "sup" if offset > 0 else "sub"
                    )
                    text = f"<{mark}>{text}</{mark}>"
                parts.append(text)
            paragraphs.append(f"<{tag}>{''.join(parts)}</{tag}>")
        return "".join(paragraphs)

    def _table_html(
            self,
            table: SlideTable,
    ) -> str:
        """合并区只输出起始单元格，保留空单元格和原始行列跨度。"""
        parts = ["<table>"]
        for index, row in enumerate(table.rows):
            tag = (
                "th" if index == 0 and table.first_row else "td"
            )
            parts.append("<tr>")
            for cell in row.cells:
                if cell.is_spanned:
                    continue
                text = self._text(cell.text_frame)
                parts.append(self._cell_html(tag, text, cell.span_height, cell.span_width))
            parts.append("</tr>")
        parts.append("</table>")
        return "".join(parts)

    def _picture(
            self,
            shape: BaseShape,
            page: Image.Image,
            area: pymupdf.IRect,
    ) -> Image.Image:
        """优先保留图上标注。渲染区域近乎纯色时读取内嵌原图。"""
        crop = page.crop(tuple(area))
        refs = shape._element.xpath(".//a:blip/@r:embed")
        if (
            not refs or
            ImageStat.Stat(crop.convert("L")).stddev[0] >= 1
        ):
            return crop
        part = shape.part.related_part(refs[0])
        data = part.blob
        if part.content_type.endswith(("emf", "wmf")):
            data = self._render_metafile(data, crop.size)
        with Image.open(BytesIO(data)) as original:
            layer = original.convert("RGBA")
        image = Image.new("RGB", layer.size, "white")
        image.paste(layer, mask=layer)
        return image

    def _figure(
            self,
            shape: BaseShape,
            image: Image.Image,
            model: BaseChatModel | None,
            folder: Path,
            numbers: Iterator[int],
    ) -> str:
        """直接截取渲染后的图形，保留图上叠加的文字、线条和标注。"""
        png = self._png(image)
        is_chart = shape.has_chart
        descriptions = shape._element.xpath("./*/p:cNvPr/@descr")
        label = (
            descriptions[0] if descriptions else shape.name
        )
        if (
            is_chart and
            shape.chart.has_title and
            shape.chart.chart_title.has_text_frame
        ):
            label = shape.chart.chart_title.text_frame.text or label
        if model is not None:
            result = self._ask(model, self.IMAGE_PROMPT, png)
            if result not in SKIPPED:
                label = result
        uri = self._image_uri(png, folder, numbers)
        kind = (
            "chart" if is_chart else "image"
        )
        return f"<figure data-type=\"{kind}\"><img src=\"{uri}\" alt=\"{escape(label)}\" loading=\"lazy\"></figure>"

    def _captions(
            self,
            shapes: list[tuple[pymupdf.Rect, BaseShape]],
            title: BaseShape | None,
            page: pymupdf.Rect,
    ) -> dict[int, int]:
        """把紧邻图表上方且居中的单段题注与图表配对，同一题注只使用一次。"""
        labels = {
            index: box
            for index, (box, shape) in enumerate(shapes)
            if (
                shape != title and
                shape.has_text_frame and
                0 < len(shape.text.strip()) <= 60 and
                not shape.text.rstrip().endswith(("。", "！", "？", "；")) and
                len(shape.text_frame.paragraphs) == 1
            )
        }
        captions = {}
        for index, (area, shape) in enumerate(shapes):
            if (
                not shape._element.tag.endswith(("}pic", "}graphicFrame")) or
                not area.intersects(page)
            ):
                continue
            matches = [
                (abs(box.y1 - area.y0), number)
                for number, box in labels.items()
                if (
                    box.y0 < area.y0 and
                    abs(box.y1 - area.y0) <= page.height * 0.035 and
                    area.width * 0.3 < box.width < area.width * 1.4 and
                    abs(box.x0 + box.x1 - area.x0 - area.x1) < area.width * .28
                )
            ]
            if matches:
                _, number = min(matches)
                captions[index] = number
                del labels[number]
        return captions

    def _slide_html(
            self,
            slide: Slide,
            image: Image.Image,
            transform: pymupdf.Matrix,
            model: BaseChatModel | None,
            folder: Path,
            numbers: Iterator[int],
    ) -> str:
        """根据位置读取图文，避免按绘制层级把标题排在正文后。"""
        page = pymupdf.Rect(0, 0, *image.size)
        shapes = self._shapes(slide.shapes, transform)
        if not slide.shapes:
            shapes = (
                (box, shape)
                for box, shape in self._shapes(slide.slide_layout.shapes, transform)
                if not shape.is_placeholder
            )
        ordered = sorted(
            shapes,
            key=lambda item: (round(item[0].y0 / image.height * 100), item[0].x0),
        )
        title = slide.shapes.title
        captions = self._captions(ordered, title, page)
        caption_indices = set(captions.values())
        labels = [
            rect
            for index, (rect, item) in enumerate(ordered)
            if (
                index not in caption_indices and
                item != title and
                item.has_text_frame and
                item.text.strip()
            )
        ]
        parts = []
        for index, (box, shape) in enumerate(ordered):
            if index in caption_indices:
                continue
            if (
                shape.has_text_frame and
                shape.text.strip()
            ):
                heading = (
                    shape == title or
                    (
                        title is None and
                        not parts and
                        box.y0 < image.height / 4 and
                        len(shape.text) <= 64
                    )
                )
                parts.append(
                    self._text(
                        shape.text_frame,
                        "h2" if heading else "p",
                    )
                )
            # SmartArt 的文字保存在关联的图示数据里。
            for rel in shape._element.xpath("./a:graphic/a:graphicData/*/@r:dm"):
                diagram = parse_xml(shape.part.related_part(rel).blob)
                for paragraph in diagram.iter("{*}p"):
                    text = "".join(node.text or "" for node in paragraph.iter("{*}t"))
                    if text.strip():
                        parts.append(f"<p>{escape(text)}</p>")
            if shape.has_table:
                block = self._table_html(shape.table)
            elif (
                shape._element.tag.endswith(("}pic", "}graphicFrame")) or
                shape._element.xpath("./p:spPr/a:blipFill")
            ):
                area = self._with_labels(box, labels, page).irect
                if area.is_empty:
                    continue
                picture = self._picture(shape, image, area)
                block = self._figure(shape, picture, model, folder, numbers)
            else:
                continue
            if index in captions:
                tag = (
                    "caption" if block.startswith("<table") else "figcaption"
                )
                caption = self._text(ordered[captions[index]][1].text_frame, tag)
                block = block.replace(">", f">{caption}", 1)
            parts.append(block)
        return "\n".join(parts)

    def to_html(
            self,
            file_path: str | Path,
            vlm: str | LLM | None = "",
            base_url: str = "",
    ) -> str:
        """在 PPTX 文件同级目录保存同名 HTML、图片和表格。"""
        path = Path(file_path).resolve()
        if path.suffix.lower() != ".pptx":
            raise ValueError("仅支持 PPTX 文档")
        if (
            not HAS_PPTX or
            not HAS_OFFICE
        ):
            raise ModuleNotFoundError("PowerPoint 解析需要安装 python-pptx、office2pdf-python 和 metafile-render")
        if not path.is_file():
            raise FileNotFoundError(path)
        model = self._model(vlm)
        folder = path.parent
        image_numbers = count(1)
        deck = Presentation(path)
        self._prepare_assets(folder)
        width, height = deck.slide_width, deck.slide_height
        pages = self._render(path, len(deck.slides))
        parts = []
        for number, (slide, image) in enumerate(zip(deck.slides, pages, strict=True), 1):
            transform = pymupdf.Matrix(image.width / width, image.height / height)
            content = self._slide_html(
                slide,
                image,
                transform,
                model,
                folder,
                image_numbers,
            )
            parts.append(f'<section data-page="{number}">{content}</section>')
        soup = self._document(path, "\n".join(parts))
        return self._save_html(path, soup, base_url)
