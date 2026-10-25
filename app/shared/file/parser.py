from __future__ import annotations

import html as html_lib
from pathlib import Path
import shutil
from urllib.parse import urljoin
from uuid import uuid4
import zipfile
import openpyxl
import bs4
import pypandoc
from markdownify import MarkdownConverter
from pdf2docx import Converter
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

    try:
        from PIL import Image, ImageOps
    except ImportError as ex:
        raise RuntimeError("转换图片需要安装 Pillow") from ex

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
    for p in soup.body.children:
        if isinstance(p, bs4.NavigableString):
            continue
        md = mc.convert_soup(
            soup=p,
        ).strip()
        list_.append(md)
    return list_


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
    # 扫描型 PDF 没有可提取文字。pdf2docx 在处理这类页面图像时，
    # 可能按 PDF 坐标系反向写入图片，导致生成的 DOCX 页面倒置。
    # 直接按页面渲染并写入 DOCX，保留页面的正常视觉方向。
    try:
        import fitz
        from docx import Document
        from docx.shared import Inches, Pt
    except ImportError:
        fitz = None
    if fitz is not None:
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
                from tempfile import TemporaryDirectory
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
    cv = Converter(
        pdf_file=file_path.absolute().__str__(),
    )
    cv.convert(
        save_path.absolute().__str__(),
        start=0,
        end=None
    )
    cv.close()
    return save_path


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
    convert_pdf_to_docx(
        file_path=file_path,
    )
    file_path = file_path.with_suffix(".docx")
    html = convert_docx_to_html(
        file_path=file_path,
        save_path=save_path,
        vlm=vlm,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        image_base_url=image_base_url,
    )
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

