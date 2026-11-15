from __future__ import annotations

import html as html_lib
from pathlib import Path
import re
import shutil
from statistics import median
from uuid import uuid4

import bs4
import pymupdf as fitz
import openpyxl
import pypandoc
from PIL import Image, ImageOps
from pptx import Presentation

from app import shared
from . import parser


IMAGE_FILE = (
    ".jpg", ".jpeg", ".png",
)


def _save_text(
        text: str,
        save_path: str | Path | None = None,
) -> None:
    if not save_path:
        return
    path = Path(save_path)
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    path.write_text(
        data=text,
        encoding="utf-8",
    )


def _pdf_style_number(
        node: bs4.Tag, 
        name: str,
) -> float:
    match = re.search(
        rf"(?:^|;)\s*{name}\s*:\s*(-?[\d.]+)pt",
        str(node.get("style") or ""),
    )
    return float(match.group(1)) if match else 0


def _pdf_paragraph_start(
        text: str,
) -> bool:
    return bool(re.match(
        r"^(?:\d+(?:\.\d+)*(?:[、.)．]\s*|\s+)|"
        r"第[\d一二三四五六七八九十百]+[章节条]|"
        r"[一二三四五六七八九十百]+[、．]|"
        r"[（(][\d一二三四五六七八九十百]+[）)]|[•●])",
        text,
    ))


def _pdf_join_lines(
        previous: str, 
        current: str,
) -> str:
    # 中文的视觉换行不应在词中插入空格；英文换行保留词间空格。
    separator = "" if re.search(
        r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]",
        previous[-1:] + current[:1],
    ) else " "
    return previous.rstrip() + separator + current.lstrip()


def _pdf_markdown_paragraphs(
        pages: list[bs4.Tag],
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
                md = parser._convert_html_to_markdown(node)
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


def _pdf_rect_style(
        rect: fitz.Rect,
) -> str:
    return (
        f"left:{rect.x0:g}pt;top:{rect.y0:g}pt;"
        f"width:{rect.width:g}pt;height:{rect.height:g}pt"
    )


def _pdf_font_style(
        spans: list[dict],
) -> str:
    span = max(spans, key=lambda item: float(item.get("size") or 1))
    size = max(float(span.get("size") or 1), 1)
    font = str(span.get("font") or "Arial")
    try:
        font = font.encode("latin1").decode("utf-8")
    except UnicodeError:
        pass
    family = html_lib.escape(font.replace("'", "\\'"), quote=True)
    color = int(span.get("color") or 0)
    weight = 700 if int(span.get("flags") or 0) & 16 else 400
    return (
        f"font-size:{size:g}pt;font-family:'{family}',Arial,'Microsoft YaHei',sans-serif;"
        f"color:#{color:06x};font-weight:{weight}"
    )


def _pdf_text_html(
        page: fitz.Page,
        table_rects: list[fitz.Rect],
) -> str:
    result = []
    layers = {
        tuple(round(value, 3) for value in origin): (
            trace["seqno"] + 1,
            trace["type"] == 1,
        )
        for trace in page.get_texttrace()
        for _, _, origin, _ in trace["chars"]
    }
    blocks = page.get_text(
        "dict",
        sort=True,
        flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES,
    ).get("blocks", [])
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
            layer = layers.get(
                tuple(round(value, 3) for value in spans[0]["origin"]),
            )
            if layer is None:
                continue
            layer, stroked = layer
            weight = ";font-weight:700" if stroked else ""
            result.append(
                f'<span class="pdf-semantic-text" style="{_pdf_rect_style(rect)};'
                f'{_pdf_font_style(spans)};z-index:{layer}{weight}">'
                f"{html_lib.escape(text)}</span>"
            )
    return "".join(result)


def _pdf_table_html(
        page: fitz.Page,
) -> tuple[str, list[fitz.Rect]]:
    result = []
    rects = []
    layer = len(page.get_bboxlog()) + 1
    spans = [
        (
            span,
            fitz.Point(
                (span["bbox"][0] + span["bbox"][2]) / 2,
                (span["bbox"][1] + span["bbox"][3]) / 2,
            ),
        )
        for block in page.get_text(
            "dict",
            flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES,
        ).get("blocks", [])
        if block.get("type") == 0
        for line in block.get("lines", [])
        for span in line.get("spans", [])
    ]
    for table_index, table in enumerate(page.find_tables(strategy="lines_strict").tables, 1):
        table_rect = fitz.Rect(table.bbox)
        # 跨越半页的少行网格通常属于图示，保留其原文字和图形。
        if table.row_count <= 2 and table_rect.height > page.rect.height * 0.5:
            continue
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
                cell_spans = [
                    span
                    for span, center in spans
                    if center in cell_rect
                ]
                font_style = _pdf_font_style(cell_spans) if cell_spans else ""
                cells.append(
                    f'<td style="left:{cell_rect.x0 - table_rect.x0:g}pt;top:0pt;'
                    f'width:{cell_rect.width:g}pt;height:{row_rect.height:g}pt;{font_style}">'
                    f"{html_lib.escape(str(value or ''))}</td>"
                )
            body.append(
                f'<tr style="left:0;top:{row_rect.y0 - table_rect.y0:g}pt;'
                f'width:{table_rect.width:g}pt;height:{row_rect.height:g}pt">'
                f"{''.join(cells)}</tr>"
            )
        result.append(
            f'<table class="pdf-semantic-table" data-table="{table_index}" '
            f'style="{_pdf_rect_style(table_rect)};z-index:{layer}">'
            f'<tbody>{"".join(body)}</tbody></table>'
        )
    return "".join(result), rects


def _pdf_image_html(
        page_index: int,
        page: fitz.Page,
        media_dir: Path,
) -> str:
    result = []
    layers = {
        tuple(round(value, 3) for value in bounds): index + 1
        for index, (kind, bounds) in enumerate(page.get_bboxlog())
        if kind == "fill-image"
    }
    for image_index, info in enumerate(page.get_image_info(xrefs=True), 1):
        xref = int(info.get("xref") or 0)
        if not xref:
            continue
        image = page.parent.extract_image(xref)
        mask = int(image.get("smask") or 0)
        suffix = "png" if mask else str(image.get("ext") or "png")
        name = f"page-{page_index + 1}-image-{image_index}.{suffix}"
        path = media_dir / name
        layer = layers.get(tuple(round(value, 3) for value in info["bbox"]), 1)
        if mask:
            pixmap = fitz.Pixmap(page.parent, xref)
            if pixmap.alpha:
                pixmap = fitz.Pixmap(pixmap, 0)
            pixmap = fitz.Pixmap(
                pixmap,
                fitz.Pixmap(page.parent, mask),
            )
            pixmap.save(path)
        else:
            path.write_bytes(image["image"])
        result.append(
            f'<img class="pdf-semantic-image" data-image="{image_index}" '
            f'src="{html_lib.escape(media_dir.name + "/" + name)}" alt="" '
            f'loading="lazy" decoding="async" '
            f'style="{_pdf_rect_style(fitz.Rect(info["bbox"]))};'
            f'z-index:{layer}">'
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
    clip &= page.rect
    if clip.is_empty:
        return ""
    name = f"page-{page_index + 1}-vector-1.png"
    path = media_dir / name
    page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=True).save(path)
    return (
        f'<img class="pdf-semantic-image" data-image-kind="vector" '
        f'loading="lazy" decoding="async" '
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
            container = bs4.BeautifulSoup(
                semantic,
                "lxml",
            ).select_one(".pdf-semantic")
            nodes = sorted(
                container.find_all(recursive=False),
                key=lambda node: (
                    _pdf_style_number(node, "top"),
                    _pdf_style_number(node, "left"),
                ),
            )
            for node in nodes:
                container.append(node.extract())
            semantic = str(container)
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
    soup = bs4.BeautifulSoup(
        markup=html,
        features="lxml",
    )
    for b in soup.find_all("blockquote"):
        b.unwrap()
    base_url = image_base_url.rstrip("/")
    for img in soup.find_all("img"):
        if not (src := img.get("src", None)):
            continue
        source_path = Path(src)
        source_name = Path(str(src).replace("\\", "/")).name
        if not vlm:
            img["src"] = (
                f"{base_url}/{source_name}" if base_url else source_name
            )
            continue
        img["alt"] = ""
        try:
            image_path = convert_image_to_png(source_path)
        except Exception as ex:
            img["src"] = (
                f"{base_url}/{source_name}" if base_url else source_name
            )
            img["alt"] = f"解析失败：{str(ex)}"
            continue
        img["src"] = (
            f"{base_url}/{image_path.name}" if base_url else image_path.name
        )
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


def _convert_text_file_to_html(
        file_path: str | Path,
        save_path: str | Path | None = None,
        **_,
) -> str:
    html = convert_markdown_to_html(
        markdown=Path(file_path).read_text(encoding="utf-8"),
    )
    _save_text(html, save_path)
    return html


def split_html_to_list(
        html: str,
) -> list[str]:
    return parser.split_html_to_list(
        html=html,
    )


def convert_html_to_markdown_list(
        html: str,
        **kwargs,
) -> list[str]:
    soup = bs4.BeautifulSoup(
        markup=html,
        features="lxml",
    )
    pdf_pages = soup.select("main.pdf-document > .pdf-page")
    if pdf_pages:
        return _pdf_markdown_paragraphs(pdf_pages)
    return parser.convert_html_to_markdown_list(
        html=html,
        **kwargs,
    )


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
    _save_text(text, save_path)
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
    root_dir = file_path.resolve().parent
    media_dir = Path(root_dir, "media")
    media_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    html_parts = ['<html><head><meta charset="utf-8"></head><body>']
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
    _save_text(text, save_path)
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
    _save_text(text, save_path)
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
    _save_text(text, save_path)
    return text


PDF_HTML_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: #e5e7eb; }
body { padding: 24px 16px; }
.pdf-document { display: flex; flex-direction: column; align-items: center; gap: 24px; }
.pdf-page { max-width: 100%; flex-shrink: 0; position: relative; background: #fff; box-shadow: 0 2px 10px rgba(0,0,0,.18); overflow: hidden; }
.pdf-semantic { position: absolute; inset: 0; overflow: hidden; line-height: normal; }
.pdf-semantic-text { position: absolute; z-index: 2; overflow: visible; white-space: pre; line-height: 1; color: #111; }
.pdf-semantic-table { position: absolute; z-index: 3; display: block; border-collapse: collapse; table-layout: fixed; padding: 0; margin: 0; }
.pdf-semantic-table tbody, .pdf-semantic-table tr { position: absolute; display: block; padding: 0; margin: 0; }
.pdf-semantic-table td { position: absolute; display: block; overflow: hidden; border: 1px solid #222; padding: 2px 3px; vertical-align: top; white-space: pre-wrap; line-height: 1; color: #111; background: #fff; }
.pdf-semantic-image { position: absolute; z-index: 1; max-width: none; }
.pdf-semantic-image[data-image-kind="vector"] { z-index: 2147483647; }
@media print {
  html, body { background: #fff; }
  body { padding: 0; }
  .pdf-document { display: block; }
  .pdf-page { max-width: none; margin: 0; box-shadow: none; break-inside: avoid; }
}
"""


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
    save_path = (
        Path(save_path) 
        if save_path
        else file_path.with_suffix(".html")
    )
    save_path.parent.mkdir(
        parents=True, 
        exist_ok=True,
    )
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
            image["src"] = f"{base_url}/{Path(src).name}"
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
        backend: str = "legacy",
        **kwargs,
) -> str:
    if backend == "docling":
        return parser.convert_file_to_html(
            file_path=file_path,
            save_path=save_path,
            image_base_url=image_base_url,
            **kwargs,
        )
    if backend != "legacy":
        raise ValueError(f"不支持的解析器: {backend}")
    ext = Path(file_path).suffix.lower()
    match ext:
        case ".md" | ".markdown" | ".txt":
            converter = _convert_text_file_to_html
        case ".docx":
            converter = convert_docx_to_html
        case ".pptx":
            converter = convert_pptx_to_html
        case ".xlsx":
            converter = convert_xlsx_to_html
        case ".pdf":
            converter = convert_pdf_to_html
        case _ if ext in IMAGE_FILE:
            converter = convert_image_to_html
        case _:
            raise Exception("未能解析的文件格式")
    return converter(
        file_path=file_path,
        save_path=save_path,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
        **kwargs,
    )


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
    _save_text(markdown, save_path)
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

