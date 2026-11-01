from __future__ import annotations

import html as html_lib
from pathlib import Path
import re
import shutil
from statistics import median
from tempfile import TemporaryDirectory
from urllib.parse import urljoin
from uuid import uuid4
import zipfile

import bs4
import fitz
import openpyxl
import pypandoc
from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from docx.table import Table
from markdownify import MarkdownConverter
from pdf2docx import Converter
from pdf2docx.font.Fonts import Fonts
from pdf2docx.image.ImagesExtractor import ImagesExtractor
from pdf2docx.page.RawPageFitz import RawPageFitz
from PIL import Image, ImageOps
from pptx import Presentation

from app import shared


IMAGE_FILE = (
    ".jpg", ".jpeg", ".png",
)


def normalize_markdown_tables(
        markdown: str,
) -> str:
    """确保表格块前后有空行，避免 pandoc 把表格当成段落文本。"""
    lines = markdown.splitlines()
    result: list[str] = []
    in_code = False
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("```"):
            in_code = not in_code
        if not in_code and line.lstrip().startswith("|"):
            if result and result[-1].strip():
                result.append("")
            while (
                    index < len(lines)
                    and lines[index].lstrip().startswith("|")
            ):
                result.append(lines[index])
                index += 1
            result.append("")
            continue
        result.append(line)
        index += 1
    return "\n".join(result)


def convert_image_to_png(file_path: str | Path) -> Path:
    """将图片转换为同目录、同名主干的 PNG，并保留源文件。"""
    image_path = Path(file_path)
    if image_path.suffix.lower() == ".png":
        return image_path
    if not image_path.is_file():
        raise FileNotFoundError(f"图片不存在: {image_path}")

    png_path = image_path.with_suffix(".png")
    if (
        png_path.is_file()
        and png_path.stat().st_mtime_ns >= image_path.stat().st_mtime_ns
    ):
        return png_path

    temporary_path = image_path.parent / f"{png_path.name}.{uuid4().hex}.tmp"
    try:
        with Image.open(image_path) as source:
            source.seek(0)
            if image_path.suffix.lower() in {".emf", ".wmf"}:
                source.load(dpi=144)
            else:
                source.load()
            frame = ImageOps.exif_transpose(source)
            target_mode = (
                "RGBA"
                if frame.mode in {"RGBA", "LA"} or "transparency" in frame.info
                else "RGB"
            )
            frame.convert(target_mode).save(
                temporary_path,
                format="PNG",
                optimize=True,
            )
        temporary_path.replace(png_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return png_path


def fill_html_with_vlm(
        html: str,
        vlm: shared.model.VLM | None,
        prompt: str = "",
        image_base_url: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        **kwargs,
) -> str:
    """
    image_url="http://127.0.0.1:9000/file/{file_id}/media/"
    """
    soup = bs4.BeautifulSoup(
        markup=html,
        features="lxml",
    )
    for b in soup.find_all("blockquote"):
        b.unwrap()
    if image_base_url and not image_base_url.endswith("/"):
        image_base_url += "/"
    for img in soup.find_all("img"):
        if not (src := img.get("src", None)):
            continue
        source_path = Path(src)
        source_name = Path(str(src).replace("\\", "/")).name
        if not vlm:
            img["src"] = urljoin(
                image_base_url,
                source_name,
            ) if image_base_url else source_name
            continue
        img["alt"] = ""
        try:
            image_path = convert_image_to_png(source_path)
        except Exception as ex:
            img["src"] = urljoin(
                image_base_url,
                source_name,
            ) if image_base_url else source_name
            img["alt"] = f"解析失败：{str(ex)}"
            continue
        img["src"] = urljoin(
            image_base_url,
            image_path.name,
        ) if image_base_url else image_path.name
        try:
            img["alt"] = vlm.extract(
                file_path=image_path,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                presence_penalty=kwargs.get("presence_penalty", 0),
            )
        except Exception as ex:
            img["alt"] = f"解析失败：{str(ex)}"
    return str(soup)


def extract_table_from_html(
        html: str,
        save_dir: str | Path | None = None,
) -> str:
    soup = bs4.BeautifulSoup(
        markup=html,
        features="lxml",
    )
    save_dir = Path(save_dir, "table")
    save_dir.mkdir(
        exist_ok=True,
        parents=True,
    )
    for i, t in enumerate(soup.find_all("table")):
        src = f"{i+1}.html"
        t["src"] = src
        if save_dir:
            with Path(save_dir, src).open(
                    mode="w+",
                    encoding="utf8"
            ) as f:
                f.write(str(t))
        p_tag = soup.new_tag("p")
        p_tag.string = f"[表格占位 src={src}]"
        t.replace_with(p_tag)
    return str(soup)


def remove_html_tag(
        html: str,
        removed_tags: str | list[str] | None = None
):
    soup = bs4.BeautifulSoup(html, "lxml")
    if remove_html_tag:
        removed_tags = (
            [removed_tags]
            if isinstance(removed_tags, str)
            else removed_tags
        )
        for node in soup.find_all(removed_tags):
            node.decompose()
    return str(soup)


def convert_markdown_to_html(
        markdown: str,
) -> str:
    parts = []
    for line in markdown.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("### "):
            parts.append(f"<h3>{html_lib.escape(line[4:])}</h3>")
        elif line.startswith("## "):
            parts.append(f"<h2>{html_lib.escape(line[3:])}</h2>")
        elif line.startswith("# "):
            parts.append(f"<h1>{html_lib.escape(line[2:])}</h1>")
        else:
            parts.append(f"<p>{html_lib.escape(line)}</p>")
    return f"<html><body>{''.join(parts)}</body></html>"


def convert_html_to_markdown_list(
        html: str,
        **kwargs,
) -> list[str]:
    list_ = []
    soup = bs4.BeautifulSoup(
        markup=html,
        features="lxml",
    )
    mc = MarkdownConverter(
        escape_asterisks=False,
        escape_underscores=False,
        escape_misc=False,
    )
    pdf_pages = soup.select("main.pdf-document > .pdf-page")
    if pdf_pages:
        return _pdf_markdown_paragraphs(pdf_pages, mc)
    for p in soup.body.children:
        if isinstance(p, bs4.NavigableString):
            continue
        md = mc.convert_soup(
            soup=p,
        ).strip()
        list_.append(md)
    return list_


def _pdf_style_number(node: bs4.Tag, name: str) -> float:
    match = re.search(
        rf"(?:^|;)\s*{name}\s*:\s*(-?[\d.]+)pt",
        str(node.get("style") or ""),
    )
    return float(match.group(1)) if match else 0


def _pdf_paragraph_start(text: str) -> bool:
    return bool(re.match(
        r"^(?:\d+(?:\.\d+)*(?:[、.)．]\s*|\s+)|"
        r"第[\d一二三四五六七八九十百]+[章节条]|"
        r"[一二三四五六七八九十百]+[、．]|"
        r"[（(][\d一二三四五六七八九十百]+[）)]|[•●])",
        text,
    ))


def _pdf_join_lines(previous: str, current: str) -> str:
    # 中文的视觉换行不应在词中插入空格；英文换行保留词间空格。
    separator = "" if re.search(
        r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]",
        previous[-1:] + current[:1],
    ) else " "
    return previous.rstrip() + separator + current.lstrip()


def _pdf_markdown_paragraphs(
        pages: list[bs4.Tag],
        converter: MarkdownConverter,
) -> list[str]:
    """恢复页内段落，只拼接分页处疑似属于同一自然段的正文。"""
    paragraphs = []
    previous = None
    previous_height = 0
    previous_page = -1
    for page_index, page in enumerate(pages):
        ratio = re.search(
            r"aspect-ratio:[\d.]+\s*/\s*([\d.]+)",
            str(page.get("style") or ""),
        )
        height = float(ratio.group(1)) if ratio else 0
        items = []
        for node in page.select(
                ".pdf-semantic-text, .pdf-semantic-table, .pdf-semantic-image"
        ):
            rect = fitz.Rect(
                _pdf_style_number(node, "left"),
                _pdf_style_number(node, "top"),
                _pdf_style_number(node, "left") + _pdf_style_number(node, "width"),
                _pdf_style_number(node, "top") + _pdf_style_number(node, "height"),
            )
            is_text = "pdf-semantic-text" in node.get("class", [])
            text = node.get_text().strip() if is_text else ""
            if is_text and (
                    not text
                    or (rect.y0 >= height * 0.88 and re.fullmatch(
                        r"[\s—–-]*\d+[\s—–-]*", text
                    ))
            ):
                continue
            items.append((node, rect, text, _pdf_style_number(node, "font-size")))
        items.sort(key=lambda item: (item[1].y0, item[1].x0))
        lines = [item for item in items if item[2]]
        left = min((item[1].x0 for item in lines), default=0)
        right = max((item[1].x1 for item in lines), default=0)
        steps = [
            b[1].y0 - a[1].y0
            for a, b in zip(lines, lines[1:])
            if 0 < b[1].y0 - a[1].y0 < max(a[3], b[3]) * 3
        ]
        line_step = median(steps) if steps else 0
        for node, rect, text, size in items:
            if not text:
                md = converter.convert_soup(soup=node).strip()
                if md:
                    paragraphs.append(md)
                previous = None
                continue
            merge = False
            if previous is not None and not _pdf_paragraph_start(text):
                previous_rect, previous_size, previous_text = previous
                same_size = abs(size - previous_size) <= max(size, previous_size) * 0.2
                if previous_page == page_index:
                    merge = (
                        same_size
                        and rect.y0 > previous_rect.y0
                        and rect.y0 - previous_rect.y0 <= line_step * 1.4
                        and previous_rect.x1 >= right - size * 1.5
                        and rect.x0 < left + size * 0.8
                    )
                elif previous_page == page_index - 1:
                    merge = (
                        same_size
                        and previous_rect.y1 >= previous_height * 0.72
                        and rect.y0 <= height * 0.3
                        and rect.x0 < left + size * 0.8
                        and not re.search(r"[。！？；：.!?;:][”’\"')）]*$", previous_text)
                    )
            if merge:
                paragraphs[-1] = _pdf_join_lines(paragraphs[-1], text)
            else:
                paragraphs.append(text)
            previous = rect, size, text
            previous_page = page_index
            previous_height = height
    return paragraphs


def convert_docx_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    """
    将word文件转到成html格式字符串，并将转换后的html内容返回。
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise Exception("文件不存在")
    root_dir = file_path.resolve().parent
    Path(root_dir, "media").mkdir(
        parents=True,
        exist_ok=True,
    )
    text = pypandoc.convert_file(
        source_file=file_path.absolute().__str__(),
        # outputfile=save_path.absolute().__str__(),
        to="html",
        extra_args=[
            f"--extract-media={root_dir.absolute().__str__()}",
        ],
    )
    text = fill_html_with_vlm(
        html=text,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
    )
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        save_path.write_text(
            text,
            encoding="utf-8",
        )
    return text


def convert_xlsx_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    """
    将Excel文件转换为HTML格式字符串，并将转换后的HTML内容返回。
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError("文件不存在")
    wb = openpyxl.load_workbook(
        filename=file_path.absolute().__str__(),
        data_only=True,
    )
    file_name = file_path.stem
    root_dir = file_path.resolve().parent
    media_dir = Path(root_dir, "media")
    media_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    html_parts = []
    html_parts.append(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>{file_name}</title>
        <style>
            body {{ font-family: Arial, "Microsoft YaHei", sans-serif; }}
            .sheet {{ margin: 20px auto; max-width: 100%; }}
            .sheet-title {{ font-size: 20px; font-weight: bold; margin: 20px 0 10px 0; }}
            table.excel-table {{
                border-collapse: collapse;
                margin: 10px 0;
                width: 100%;
            }}
            table.excel-table th,
            table.excel-table td {{
                border: 1px solid #ccc;
                padding: 6px 8px;
                vertical-align: top;
            }}
        </style>
    </head>
    <body>
    """)
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        html_parts.append('<div class="sheet">')
        html_parts.append(f'<div class="sheet-title">{sheet_name}</div>')
        html_parts.append('<table class="excel-table">')
        for row in ws.iter_rows():
            html_parts.append('<tr>')
            for cell in row:
                value = cell.value if cell.value is not None else ""
                value = str(value).replace("\n", "<br>")
                html_parts.append(f"<td>{value}</td>")
            html_parts.append('</tr>')

        html_parts.append('</table>')
        html_parts.append('</div>')
    html_parts.append("""
    </body>
    </html>
    """)
    text = "".join(html_parts)
    text = fill_html_with_vlm(
        html=text,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
    )
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        save_path.write_text(
            text,
            encoding="utf-8",
        )
    return text


def convert_pptx_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError("文件不存在")
    prs = Presentation(
        pptx=file_path.absolute().__str__(),
    )
    file_name = file_path.stem
    root_dir = file_path.resolve().parent
    media_dir = Path(root_dir, "media")
    media_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    html_parts = []
    html_parts.append(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>{file_name}</title>
        <style>
            body {{ font-family: Arial, "Microsoft YaHei", sans-serif; }}
            .slide {{ border: 1px solid #ccc; padding: 20px; margin: 20px auto; max-width: 900px; }}
            .slide-title {{ font-size: 24px; font-weight: bold; margin-bottom: 10px; }}
            .slide p {{ margin: 6px 0; }}
            .slide img {{ max-width: 100%; display: block; margin: 10px 0; }}
            /* 表格样式 */
            table.ppt-table {{
                border-collapse: collapse;
                margin: 10px 0;
                width: 100%;
            }}
            table.ppt-table th,
            table.ppt-table td {{
                border: 1px solid #ccc;
                padding: 6px 8px;
                vertical-align: top;
            }}
        </style>
    </head>
    <body>
    """)
    for idx, slide in enumerate(prs.slides, start=1):
        html_parts.append('<div class="slide">')
        html_parts.append(f'<div class="slide-title">第 {idx} 页</div>')
        for shape in slide.shapes:
            if getattr(shape, "has_table", False):
                table = shape.table
                html_parts.append('<table class="ppt-table">')
                for row in table.rows:
                    html_parts.append('<tr>')
                    for cell in row.cells:
                        text = (cell.text or "").strip()
                        text = text.replace("\n", "<br>")
                        html_parts.append(f"<td>{text}</td>")
                    html_parts.append('</tr>')
                html_parts.append('</table>')
                continue
            if hasattr(shape, "text") and shape.text.strip():
                text = shape.text.strip().replace("\n", "<br>")
                html_parts.append(f"<p>{text}</p>")
            if shape.shape_type == 13:
                image = shape.image
                ext = image.ext
                img_name = f"{id(shape)}.{ext}"
                img_path = Path(media_dir, img_name)
                with img_path.open(mode="wb") as f:
                    f.write(image.blob)
                img_src = img_path.absolute().__str__()
                html_parts.append(f'<img src="{img_src}" alt="">')
        html_parts.append('</div>')
    html_parts.append("""
    </body>
    </html>
    """)
    text = "".join(html_parts)
    text = fill_html_with_vlm(
        html=text,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
    )
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        save_path.write_text(
            text,
            encoding="utf-8",
        )
    return text


def convert_image_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    """
    将图片文件转换为HTML格式字符串，并将转换后的HTML内容返回。
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError("文件不存在")
    if file_path.suffix.lower() not in IMAGE_FILE:
        raise ValueError(f"不支持的图片格式: {file_path.suffix}")
    file_name = file_path.stem
    root_dir = file_path.resolve().parent
    media_dir = Path(root_dir, "media")
    media_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    img_name = file_path.name
    img_dest = Path(media_dir, img_name)
    if not img_dest.exists():
        shutil.copy2(file_path, img_dest)
    img_src = img_dest.absolute().__str__()
    if image_base_url:
        img_src = f"{image_base_url.rstrip('/')}/{img_name}"
    alt_text = ""
    if vlm:
        try:
            alt_text = vlm.extract(
                file_path=file_path,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                presence_penalty=kwargs.get("presence_penalty", 0),
            )
        except Exception as ex:
            alt_text = f"解析失败：{str(ex)}"
    alt_attribute = html_lib.escape(str(alt_text or ""), quote=True)
    html_parts = []
    html_parts.append(f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>{file_name}</title>
        <style>
            body {{ font-family: Arial, "Microsoft YaHei", sans-serif; padding: 20px; }}
            .image-container {{ text-align: center; }}
            .image-container img {{ max-width: 100%; height: auto; }}
            .image-description {{ margin-top: 10px; color: #666; }}
        </style>
    </head>
    <body>
        <div class="image-container">
            <img src="{img_src}" alt="{alt_attribute}">
        </div>
    </body>
    </html>
    """)
    text = "".join(html_parts)
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        save_path.write_text(
            text,
            encoding="utf-8",
        )
    return text


def convert_pdf_to_docx(
        file_path: str | Path,
        save_path: str | Path | None = None,
        **kwargs,
) -> Path:
    file_path = Path(file_path)
    if file_path.suffix.lower() != ".pdf":
        raise Exception("不是pdf文件。")
    save_path = (
        Path(save_path)
        if save_path
        else file_path.with_suffix(".docx")
    )
    save_path.parent.mkdir(parents=True, exist_ok=True)
    # 扫描型 PDF 没有可提取文字。pdf2docx 在处理这类页面图像时，
    # 可能按 PDF 坐标系反向写入图片，导致生成的 DOCX 页面倒置。
    # 直接按页面渲染并写入 DOCX，保留页面的正常视觉方向。
    pdf = fitz.open(file_path.absolute().__str__())
    try:
        scanned = all(not page.get_text("text").strip() for page in pdf)
        if scanned and len(pdf):
            document = Document()
            first_page = pdf[0]
            page_width = float(first_page.rect.width) / 72
            page_height = float(first_page.rect.height) / 72
            for section in document.sections:
                section.page_width = Inches(page_width)
                section.page_height = Inches(page_height)
                section.top_margin = Pt(0)
                section.bottom_margin = Pt(0)
                section.left_margin = Pt(0)
                section.right_margin = Pt(0)
            with TemporaryDirectory(prefix="llmchat-pdf-") as temp_dir:
                for index, page in enumerate(pdf):
                    image_path = Path(temp_dir, f"page-{index + 1}.png")
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                    pixmap.save(image_path.__str__())
                    paragraph = document.add_paragraph()
                    paragraph.paragraph_format.space_before = Pt(0)
                    paragraph.paragraph_format.space_after = Pt(0)
                    paragraph.add_run().add_picture(
                        image_path.__str__(),
                        width=Inches(page_width),
                    )
                    if index < len(pdf) - 1:
                        document.add_page_break()
                document.save(save_path.__str__())
            return save_path
    finally:
        pdf.close()
    # pdf2docx 会把表格内的矢量图形误判成覆盖整张表格的图片。
    # 转换前只替换这一类图片：表格线条保留为 Word 表格，Logo 等
    # 非规则矢量内容仍作为单独图片放回原单元格。
    def covers_table(image, table):
        return (
            (image & table).get_area() >= table.get_area() * 0.9
            and image.get_area() <= table.get_area() * 1.25
        )

    class TableAwareRawPage(RawPageFitz):
        def _preprocess_shapes(self, **settings):
            shapes, images = super()._preprocess_shapes(**settings)
            if not images:
                return shapes, images
            tables = [
                table
                for table in self.page_engine.find_tables().tables
                if any(
                    covers_table(fitz.Rect(image["bbox"]), fitz.Rect(table.bbox))
                    for image in images
                )
            ]
            if not tables:
                return shapes, images

            paths = self._init_paths(**settings)
            table_bboxes = [fitz.Rect(table.bbox) for table in tables]
            restored_images = [
                image
                for image in images
                if not any(
                    covers_table(fitz.Rect(image["bbox"]), table)
                    for table in table_bboxes
                )
            ]
            for table in tables:
                for cell in table.cells:
                    cell_rect = fitz.Rect(cell) + (-1, -1, 1, 1)
                    cell_paths = [
                        path
                        for path in paths
                        if not path.is_iso_oriented
                        and cell_rect.contains(path.bbox)
                    ]
                    if not cell_paths:
                        continue
                    bbox = fitz.Rect()
                    for path in cell_paths:
                        bbox |= path.bbox
                    restored_images.append(
                        ImagesExtractor(self.page_engine).clip_page_to_dict(
                            bbox=bbox,
                            rm_image=True,
                            clip_image_res_ratio=settings["clip_image_res_ratio"],
                        )
                    )
            shapes.extend(
                shape
                for path in paths
                if path.is_iso_oriented
                and any(
                    (table + (-1, -1, 1, 1)).contains(path.bbox)
                    for table in table_bboxes
                )
                for shape in path.to_shapes()
            )
            return shapes, restored_images

    cv = Converter(pdf_file=str(file_path.absolute()))
    repaired_pages = set()
    try:
        settings = cv.default_settings
        cv.load_pages().parse_document(**settings)
        fonts = None
        for page in cv.pages:
            if not page.float_images:
                continue
            source_page = cv.fitz_doc[page.id]
            tables = source_page.find_tables().tables
            if not any(
                    covers_table(image.bbox, fitz.Rect(table.bbox))
                    for image in page.float_images
                    for table in tables
            ):
                continue
            if fonts is None:
                fonts = Fonts.extract(cv.fitz_doc)
            raw = TableAwareRawPage(source_page)
            raw.restore(**settings)
            raw.clean_up(**settings)
            raw.process_font(fonts)
            page.float_images.reset(raw.blocks.floating_image_blocks)
            raw.margin = page.margin = raw.calculate_margin(**settings)
            page.sections.reset(raw.parse_section(**settings))
            repaired_pages.add(page.id)
        cv.parse_pages(**settings).make_docx(str(save_path.absolute()), **settings)
    finally:
        cv.close()
    if repaired_pages:
        document = Document(save_path)
        page_id = 0
        for element in document.element.body:
            if page_id in repaired_pages:
                if element.tag == qn("w:tbl"):
                    # Word 固定行高会裁掉重新排版后的末行文字。
                    for row in Table(element, document).rows:
                        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
                # pdf2docx 的页坐标浮图不应再受锚点单元格布局影响。
                for anchor in element.iter(qn("wp:anchor")):
                    anchor.set("layoutInCell", "0")
            if element.tag == qn("w:p"):
                sections = element.xpath("./w:pPr/w:sectPr")
                if sections:
                    break_type = sections[0].find(qn("w:type"))
                    if break_type is None or break_type.get(qn("w:val")) in (
                            "nextPage", "oddPage", "evenPage",
                    ):
                        page_id += 1
        document.save(save_path)
    return save_path


PDF_HTML_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #e5e7eb; }
body { padding: 24px 16px; }
.pdf-document { display: flex; flex-direction: column; align-items: center; gap: 24px; }
.pdf-page { max-width: 100%; flex-shrink: 0; position: relative; background: #fff; box-shadow: 0 2px 10px rgba(0,0,0,.18); overflow: hidden; }
.pdf-semantic { position: absolute; inset: 0; overflow: hidden; line-height: normal; }
.pdf-semantic-text { position: absolute; z-index: 2; overflow: hidden; white-space: pre-wrap; line-height: 1.08; color: #111; }
.pdf-semantic-table { position: absolute; z-index: 3; display: block; border-collapse: collapse; table-layout: fixed; padding: 0; margin: 0; }
.pdf-semantic-table tbody, .pdf-semantic-table tr { position: absolute; display: block; padding: 0; margin: 0; }
.pdf-semantic-table td { position: absolute; display: block; overflow: hidden; border: 1px solid #222; padding: 2px 3px; vertical-align: top; line-height: 1.08; color: #111; background: #fff; }
.pdf-semantic-image { position: absolute; z-index: 4; max-width: none; }
@media print {
  html, body { background: #fff; }
  body { padding: 0; }
  .pdf-document { display: block; }
  .pdf-page { max-width: none; margin: 0; box-shadow: none; break-inside: avoid; }
}
"""


def _pdf_rect_style(
        rect: fitz.Rect,
) -> str:
    return (
        f"left:{rect.x0:g}pt;top:{rect.y0:g}pt;"
        f"width:{rect.width:g}pt;height:{rect.height:g}pt"
    )


def _pdf_text_html(
        page: fitz.Page,
        table_rects: list[fitz.Rect],
) -> str:
    result = []
    blocks = page.get_text("dict", sort=True).get("blocks", [])
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(str(span.get("text") or "") for span in spans)
            if not text:
                continue
            rect = fitz.Rect(line.get("bbox", (0, 0, 0, 0)))
            if any(rect.intersects(table_rect) for table_rect in table_rects):
                continue
            size = max(float(spans[0].get("size") or 1), 1)
            family = html_lib.escape(str(spans[0].get("font") or "Arial"))
            result.append(
                f'<span class="pdf-semantic-text" style="{_pdf_rect_style(rect)};'
                f'font-size:{size:g}pt;font-family:{family}">'
                f"{html_lib.escape(text)}</span>"
            )
    return "".join(result)


def _pdf_table_html(
        page: fitz.Page,
) -> tuple[str, list[fitz.Rect]]:
    result = []
    rects = []
    for table_index, table in enumerate(page.find_tables().tables, 1):
        table_rect = fitz.Rect(table.bbox)
        rects.append(table_rect)
        extracted = table.extract()
        body = []
        for row_index, row in enumerate(table.rows):
            row_rect = fitz.Rect(row.bbox)
            cells = []
            for column_index, cell in enumerate(row.cells):
                if cell is None:
                    continue
                cell_rect = fitz.Rect(cell)
                value = extracted[row_index][column_index]
                cells.append(
                    f'<td style="left:{cell_rect.x0 - table_rect.x0:g}pt;top:0pt;'
                    f'width:{cell_rect.width:g}pt;height:{row_rect.height:g}pt">'
                    f"{html_lib.escape(str(value or ''))}</td>"
                )
            body.append(
                f'<tr style="left:0;top:{row_rect.y0 - table_rect.y0:g}pt;'
                f'width:{table_rect.width:g}pt;height:{row_rect.height:g}pt">'
                f"{''.join(cells)}</tr>"
            )
        result.append(
            f'<table class="pdf-semantic-table" data-table="{table_index}" '
            f'style="{_pdf_rect_style(table_rect)}"><tbody>{"".join(body)}</tbody></table>'
        )
    return "".join(result), rects


def _pdf_image_html(
        page_index: int,
        page: fitz.Page,
        media_dir: Path,
) -> str:
    result = []
    for image_index, info in enumerate(page.get_image_info(xrefs=True), 1):
        xref = int(info.get("xref") or 0)
        if not xref:
            continue
        image = page.parent.extract_image(xref)
        suffix = str(image.get("ext") or "png")
        name = f"page-{page_index + 1}-image-{image_index}.{suffix}"
        path = media_dir / name
        if not path.exists():
            path.write_bytes(image["image"])
        rects = page.get_image_rects(xref) or [fitz.Rect(info["bbox"])]
        for rect in rects:
            result.append(
                f'<img class="pdf-semantic-image" data-image="{image_index}" '
                f'src="{html_lib.escape(media_dir.name + "/" + name)}" alt="" '
                f'style="{_pdf_rect_style(fitz.Rect(rect))}">'
            )
    return "".join(result)


def _pdf_vector_image_html(
        page_index: int,
        page: fitz.Page,
        media_dir: Path,
        table_rects: list[fitz.Rect],
) -> str:
    candidates = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"])
        if (
                len(drawing.get("items", [])) > 2
                and rect.width > 2
                and rect.height > 2
                and not any(rect.get_area() > table.get_area() * 0.5 for table in table_rects)
        ):
            candidates.append(rect)
    if not candidates:
        return ""
    clip = fitz.Rect(
        min(rect.x0 for rect in candidates),
        min(rect.y0 for rect in candidates),
        max(rect.x1 for rect in candidates),
        max(rect.y1 for rect in candidates),
    )
    name = f"page-{page_index + 1}-vector-1.png"
    path = media_dir / name
    if not path.exists():
        page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=True).save(path)
    return (
        f'<img class="pdf-semantic-image" data-image-kind="vector" '
        f'src="{html_lib.escape(media_dir.name + "/" + name)}" alt="" '
        f'style="{_pdf_rect_style(clip)}">'
    )


def _convert_pdf_to_semantic_html(
        file_path: Path,
        save_path: Path,
) -> str:
    media_dir = save_path.parent / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    with fitz.open(file_path) as document:
        pages = []
        print_styles = []
        for index, page in enumerate(document):
            tables, table_rects = _pdf_table_html(page)
            semantic = (
                '<div class="pdf-semantic" aria-label="PDF semantic content">'
                f"{_pdf_text_html(page, table_rects)}"
                f"{tables}"
                f"{_pdf_image_html(index, page, media_dir)}"
                f"{_pdf_vector_image_html(index, page, media_dir, table_rects)}"
                "</div>"
            )
            width, height = page.rect.width, page.rect.height
            pages.append(
                f'<section class="pdf-page" data-page="{index + 1}" '
                f'style="width:{width:g}pt;aspect-ratio:{width:g} / {height:g}">{semantic}</section>'
            )
            print_styles.append(
                f"@page pdf-page-{index + 1} {{ size: {width:g}pt {height:g}pt; margin: 0; }}"
            )
        html = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{html_lib.escape(file_path.stem)}</title>'
            f"<style>{PDF_HTML_CSS}\n{''.join(print_styles)}</style>"
            f'</head><body><main class="pdf-document">{"".join(pages)}</main></body></html>'
        )
    save_path.write_text(html, encoding="utf-8")
    return html


def convert_pdf_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.4,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    file_path = Path(file_path)
    if not file_path.exists():
        raise Exception("文件不存在")
    save_path = Path(save_path) if save_path else file_path.with_suffix(".html")
    save_path.parent.mkdir(parents=True, exist_ok=True)
    html = _convert_pdf_to_semantic_html(
        file_path=file_path,
        save_path=save_path,
    )
    soup = bs4.BeautifulSoup(html, "lxml")
    base_url = image_base_url.rstrip("/")
    for image in soup.select(".pdf-semantic-image"):
        src = str(image.get("src") or "")
        image_path = save_path.parent / src
        if vlm and image_path.is_file():
            image["alt"] = vlm.extract(
                file_path=image_path,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                presence_penalty=kwargs.get("presence_penalty", 0),
            )
        if base_url:
            image["src"] = urljoin(f"{base_url}/", src)
    html = str(soup)
    save_path.write_text(html, encoding="utf-8")
    return html


def convert_file_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.6,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    ext = Path(file_path).suffix.lower()
    html = ""
    match ext:
        case "md" | ".md" | "markdown" | ".markdown" | "txt" | ".txt":
            html = convert_markdown_to_html(
                markdown=Path(file_path).read_text(encoding="utf-8"),
            )
            if save_path:
                save_path = Path(save_path)
                save_path.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )
                save_path.write_text(
                    html,
                    encoding="utf-8",
                )
        case "docx" | ".docx":
            html = convert_docx_to_html(
                file_path=file_path,
                save_path=save_path,
                vlm=vlm,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                image_base_url=image_base_url,
                **kwargs,
            )
        case "pptx" | ".pptx":
            html = convert_pptx_to_html(
                file_path=file_path,
                save_path=save_path,
                vlm=vlm,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                image_base_url=image_base_url,
                **kwargs,
            )
        case "xlsx" | ".xlsx":
            html = convert_xlsx_to_html(
                file_path=file_path,
                save_path=save_path,
                vlm=vlm,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                image_base_url=image_base_url,
                **kwargs,
            )
        case ".pdf":
            html = convert_pdf_to_html(
                file_path=file_path,
                save_path=save_path,
                vlm=vlm,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                image_base_url=image_base_url,
                **kwargs,
            )
        case ".jpg" | ".jpeg" | ".png":
            html = convert_image_to_html(
                file_path=file_path,
                save_path=save_path,
                vlm=vlm,
                prompt=prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                image_base_url=image_base_url,
                **kwargs,
            )
        case _:
            raise Exception("未能解析的文件格式")
    return html


def convert_file_to_markdown(
        file_path: str | Path,
        save_path: str | Path | None = None,
        vlm: shared.model.VLM | None = None,
        prompt: str = "",
        temperature: float = 0.6,
        max_tokens: int = 8 * 1024,
        image_base_url: str = "",
        **kwargs,
) -> str:
    html = convert_file_to_html(
        file_path=file_path,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
        **kwargs,
    )
    markdown = "\n\n".join(
        md
        for md in convert_html_to_markdown_list(html)
        if md
    )
    if save_path:
        save_path = Path(save_path)
        save_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        save_path.write_text(
            markdown,
            encoding="utf-8",
        )
    return markdown


def convert_markdown_to_docx(
        markdown: str,
        save_path: str | Path,
        reference: str | Path | None = None,
) -> Path:
    save_path = Path(save_path)
    save_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    extra_args = [
        "--wrap=none",
    ]
    if reference:
        extra_args.append(
            f"--reference-doc={Path(reference).expanduser().absolute()}"
        )
    markdown = normalize_markdown_tables(markdown)
    pypandoc.convert_text(
        source=markdown,
        to="docx",
        format="gfm",
        outputfile=str(save_path.absolute()),
        extra_args=extra_args,
    )
    return save_path

