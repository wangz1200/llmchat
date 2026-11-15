from __future__ import annotations

import importlib.util
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from zipfile import ZipFile

import pymupdf as fitz
from bs4 import BeautifulSoup
from docling_core.types.doc import DocItemLabel, DoclingDocument
from PIL import Image, ImageFile

from app.shared.file import parser, parser_v1
from app.shared.file.parser import (
    convert_file_to_html,
    convert_file_to_markdown,
    convert_html_to_markdown_list,
    prepared_docx,
    repair_png_checksums,
    split_html_to_list,
)


def png_bytes() -> bytes:
    stream = BytesIO()
    Image.new("RGB", (24, 16), (12, 87, 143)).save(stream, format="PNG")
    return stream.getvalue()


def damaged_png(
        data: bytes,
) -> bytes:
    damaged = bytearray(data)
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        if data[offset + 4:offset + 8] == b"IDAT":
            damaged[offset + 8 + length - 1] ^= 1
            return bytes(damaged)
        offset += length + 12
    raise AssertionError("Fixture is missing IDAT")


class HtmlFidelityTests(TestCase):

    def test_native_pdf_preserves_image_transparency(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "transparent.pdf")
            stream = BytesIO()
            image = Image.new("RGBA", (24, 16), (255, 0, 0, 0))
            image.putpixel((12, 8), (255, 0, 0, 255))
            image.save(stream, format="PNG")
            with fitz.open() as document:
                page = document.new_page()
                page.insert_image(fitz.Rect(40, 50, 280, 210), stream=stream.getvalue())
                document.save(source)
            html = parser.convert_pdf_to_html(source)
            tag = BeautifulSoup(html, "lxml").select_one("img[data-image]")
            with Image.open(source.parent / tag["src"]) as extracted:
                self.assertEqual(extracted.mode, "RGBA")
                self.assertEqual(extracted.getpixel((0, 0))[3], 0)
                self.assertEqual(extracted.getpixel((12, 8))[3], 255)

    def test_native_pdf_keeps_image_occurrences_and_layout_order_without_models(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "repeated-image.pdf")
            output = Path(directory, "result.html")
            with fitz.open() as document:
                page = document.new_page(width=480, height=600)
                page.insert_text((40, 50), "Before image and table")
                for rect in ((40, 80, 80, 110), (280, 300, 320, 330), (40, 350, 80, 380)):
                    page.insert_image(fitz.Rect(rect), stream=png_bytes())
                for x in (40, 140, 240):
                    page.draw_line((x, 180), (x, 240))
                for y in (180, 210, 240):
                    page.draw_line((40, y), (240, y))
                for point, value in (((50, 200), "One"), ((150, 200), "Two"), ((50, 230), "Three"), ((150, 230), "Four")):
                    page.insert_text(point, value)
                page.insert_text((40, 420), "After image and table")
                document.save(source)
            with patch.object(parser, "_converter", side_effect=AssertionError("Models must not run")):
                html = parser.convert_pdf_to_html(source, save_path=output)
            soup = BeautifulSoup(html, "lxml")
            images = soup.select("img[data-image]")
            self.assertEqual(len(images), 3)
            self.assertEqual(len({image["style"] for image in images}), 3)
            self.assertTrue(all((output.parent / image["src"]).is_file() for image in images))
            self.assertTrue(all(image["loading"] == "lazy" for image in images))
            self.assertEqual(len(soup.select("table.pdf-semantic-table")), 1)
            nodes = soup.select_one(".pdf-semantic").find_all(recursive=False)
            positions = [(parser._pdf_style_number(node, "top"), parser._pdf_style_number(node, "left")) for node in nodes]
            self.assertEqual(positions, sorted(positions))

    def test_docling_container_splits_into_complete_semantic_elements(self) -> None:
        html = '<div class="page"><h2>标题</h2><p>储量10<sup>4</sup>t</p><table><tr><td rowspan="2">I</td><td>12</td></tr><tr><td>34</td></tr></table><figure><img src="media/a.png"></figure></div>'
        blocks = split_html_to_list(html)
        self.assertEqual(len(blocks), 4)
        rebuilt = BeautifulSoup("".join(blocks), "lxml")
        self.assertEqual(rebuilt.find("td")["rowspan"], "2")
        self.assertEqual(rebuilt.find("sup").get_text(), "4")
        self.assertEqual(rebuilt.find("img")["src"], "media/a.png")
        self.assertEqual(len(rebuilt.find_all("tr")), 2)

    def test_markdown_keeps_merged_cells_scientific_units_and_chinese_bold(self) -> None:
        html = '<h2>储量</h2><p><strong>主要研究人员：</strong>张三，10<sup>4</sup>t，K<sub>b</sub></p><table><tr><th colspan="2">数据</th></tr><tr><td rowspan="2">I</td><td>12</td></tr><tr><td>34</td></tr></table>'
        markdown = "\n\n".join(convert_html_to_markdown_list(html))
        self.assertIn("10<sup>4</sup>t", markdown)
        self.assertIn("K<sub>b</sub>", markdown)
        self.assertIn("<strong>主要研究人员：</strong>张三", markdown)
        soup = BeautifulSoup(markdown, "lxml")
        self.assertEqual(soup.find("th")["colspan"], "2")
        self.assertEqual(soup.find("td")["rowspan"], "2")
        self.assertEqual(len(soup.find_all("tr")), 3)

    def test_bare_text_is_retained_and_not_reinterpreted_as_markup(self) -> None:
        blocks = split_html_to_list("<body>开头 &lt;tag&gt; &amp; 内容<p>正文</p>结尾</body>")
        self.assertEqual(len(blocks), 3)
        self.assertEqual(BeautifulSoup("".join(blocks), "lxml").get_text(), "开头 <tag> & 内容正文结尾")
        markdown = "\n".join(convert_html_to_markdown_list("<body>开头<p>正文</p>结尾</body>"))
        self.assertIn("开头", markdown)
        self.assertIn("结尾", markdown)

    def test_markdown_keeps_nested_markup_and_literal_code_without_comments(self) -> None:
        html = (
            '<p>正文<strong>加粗10<sup>4</sup></strong>，K<sub>b</sub>，<b>重点</b>，'
            '<span>&lt;node&gt;</span><code>\\&lt;tag\\&gt; &amp; a_b</code> '
            '<kbd>&lt;键&gt;</kbd> <samp>&lt;输出&gt;</samp><!--隐形<tag>--></p>'
            '<table><tr><td rowspan="2"><strong>表头</strong><table><tr><td>嵌套</td>'
            '</tr></table></td><td>1</td></tr><tr><td>2</td></tr></table>'
        )
        markdown = "\n\n".join(convert_html_to_markdown_list(html))
        rendered = BeautifulSoup(parser.convert_markdown_to_html(markdown), "lxml")
        expected = BeautifulSoup(html, "lxml").get_text()
        self.assertEqual("".join(rendered.body.get_text().split()), "".join(expected.split()))
        self.assertIn("<strong>加粗10<sup>4</sup></strong>", markdown)
        self.assertIn("<sub>b</sub>", markdown)
        self.assertIn("<b>重点</b>", markdown)
        self.assertNotIn("隐形", markdown)
        self.assertEqual(len(rendered.select("table")), 2)
        self.assertIsNotNone(rendered.select_one('td[rowspan="2"]'))

    def test_v1_docling_backend_forwards_to_formal_parser(self) -> None:
        with patch("app.shared.file.parser.convert_file_to_html", return_value="<p>正文</p>") as convert:
            result = parser_v1.convert_file_to_html("source.docx", save_path="target.html", backend="docling", image_base_url="https://example.test/media")
        self.assertEqual(result, "<p>正文</p>")
        self.assertEqual(convert.call_args.kwargs["image_base_url"], "https://example.test/media")
        self.assertEqual(convert.call_args.kwargs["save_path"], "target.html")

    def test_markdown_output_keeps_html_assets_next_to_markdown(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.docx")
            source.write_bytes(b"source")
            output = Path(directory, "result/report.md")
            with patch("app.shared.file.parser.convert_file_to_html", return_value="<p>10<sup>4</sup>t</p>") as convert:
                markdown = convert_file_to_markdown(
                    file_path=source,
                    save_path=output,
                )
            self.assertEqual(convert.call_args.kwargs["save_path"], output.with_suffix(".html"))
            self.assertEqual(output.read_text(encoding="utf-8"), markdown)
            self.assertIn("10<sup>4</sup>t", markdown)
            self.assertEqual(source.read_bytes(), b"source")

    def test_cached_v1_pdf_html_keeps_paragraph_conversion(self) -> None:
        import pymupdf as fitz

        with TemporaryDirectory() as directory:
            source = Path(directory, "source.pdf")
            with fitz.open() as document:
                page = document.new_page()
                page.insert_text((50, 60), "Cached PDF paragraph.")
                document.save(source)
            html = parser_v1.convert_pdf_to_html(source)
            self.assertEqual(
                convert_html_to_markdown_list(html),
                parser_v1.convert_html_to_markdown_list(html),
            )
            self.assertIn("Cached PDF paragraph.", "\n".join(convert_html_to_markdown_list(html)))

    def test_output_cannot_overwrite_source(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.docx")
            source.write_bytes(b"source")
            with self.assertRaises(ValueError):
                convert_file_to_html(source, save_path=source)
            with self.assertRaises(ValueError):
                convert_file_to_markdown(source, save_path=source)
            self.assertEqual(source.read_bytes(), b"source")


class PngRecoveryTests(TestCase):

    def test_checksum_repair_preserves_every_pixel_without_global_tolerance(self) -> None:
        original = png_bytes()
        corrupt = damaged_png(original)
        previous_tolerance = ImageFile.LOAD_TRUNCATED_IMAGES
        with Image.open(BytesIO(corrupt)) as image:
            with self.assertRaises(OSError):
                image.load()
        repaired = repair_png_checksums(corrupt)
        with Image.open(BytesIO(repaired)) as image:
            image.verify()
        with Image.open(BytesIO(original)) as expected, Image.open(BytesIO(repaired)) as actual:
            self.assertEqual(actual.size, expected.size)
            self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual(ImageFile.LOAD_TRUNCATED_IMAGES, previous_tolerance)

    def test_valid_png_is_not_rewritten(self) -> None:
        data = png_bytes()
        self.assertEqual(repair_png_checksums(data), data)

    def test_incomplete_png_fails_instead_of_inventing_missing_pixels(self) -> None:
        with self.assertRaises(ValueError):
            repair_png_checksums(png_bytes()[:-16])

    def test_docx_repair_uses_temporary_copy_and_leaves_original_unchanged(self) -> None:
        corrupt = damaged_png(png_bytes())
        with TemporaryDirectory() as directory:
            source = Path(directory) / "报告.docx"
            with ZipFile(source, "w") as archive:
                archive.writestr("word/document.xml", "<document>原文</document>")
                archive.writestr("word/media/image.png", corrupt)
            original = source.read_bytes()
            with prepared_docx(source) as repaired:
                self.assertNotEqual(source, repaired)
                with ZipFile(repaired) as archive:
                    self.assertEqual(archive.read("word/document.xml"), "<document>原文</document>".encode())
                    with Image.open(BytesIO(archive.read("word/media/image.png"))) as image:
                        image.load()
                        self.assertEqual(image.getpixel((0, 0)), (12, 87, 143))
                self.assertEqual(source.read_bytes(), original)
            self.assertFalse(repaired.exists())
            self.assertEqual(source.read_bytes(), original)


@skipUnless(importlib.util.find_spec("docling") is not None, "Docling optional dependency is not installed")
class DoclingConversionTests(TestCase):

    def test_docling_result_without_picture_data_can_still_export_html(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._source(root)
            output = root / "result.html"
            document = DoclingDocument(name="Docling result")
            document.add_text(label=DocItemLabel.TEXT, text="Docling parsed content")
            document.add_picture()
            converter = Mock()
            converter.convert.return_value = SimpleNamespace(status=parser.ConversionStatus.SUCCESS, document=document)
            with patch.object(parser, "_converter", return_value=converter):
                html = convert_file_to_html(source, save_path=output)
            self.assertIn("Docling parsed content", BeautifulSoup(html, "lxml").get_text())
            self.assertEqual(output.read_text(encoding="utf-8"), html)

    def _source(
            self,
            directory: Path,
    ) -> Path:
        from docx import Document

        image = directory / "source.png"
        image.write_bytes(png_bytes())
        source = directory / "source.docx"
        document = Document()
        document.add_heading("测试报告", level=1)
        document.add_paragraph("正文10万t")
        document.add_picture(str(image))
        document.save(source)
        return source

    def test_docling_exports_local_media_and_rewrites_http_urls(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._source(root)
            output = root / "result/report.html"
            html = convert_file_to_html(
                file_path=source,
                save_path=output,
                image_base_url="https://files.example/file/42/media/",
            )
            soup = BeautifulSoup(html, "lxml")
            image = soup.find("img")
            self.assertTrue(image["src"].startswith("https://files.example/file/42/media/"))
            self.assertTrue((output.parent / "media" / Path(image["src"]).name).is_file())
            self.assertEqual(output.read_text(encoding="utf-8"), html)
            self.assertFalse(list(output.parent.glob(".docling-*")))

    def test_missing_exported_image_does_not_publish_incomplete_html(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._source(root)
            output = root / "report.html"
            output.write_text("previous", encoding="utf-8")
            converter = Mock()
            document = Mock(pictures=[])
            converter.convert.return_value = SimpleNamespace(status=parser.ConversionStatus.SUCCESS, document=document)
            document.save_as_html.side_effect = lambda path, **kwargs: path.write_text('<html><body><img src="media/missing.png"></body></html>', encoding="utf-8")
            with patch.object(parser, "_converter", return_value=converter):
                with self.assertRaisesRegex(FileNotFoundError, "Docling 图片文件不存在"):
                    convert_file_to_html(file_path=source, save_path=output)
            self.assertEqual(output.read_text(encoding="utf-8"), "previous")
            self.assertFalse((root / "media").exists())
            self.assertFalse(list(root.glob(".docling-*")))

    def test_sync_agent_uses_docling_by_default(self) -> None:
        from types import SimpleNamespace

        from app.agent.file import SERVER_BASE_URL, SyncFileAgent

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._source(root)
            agent = SyncFileAgent(state=SimpleNamespace(lm={}))
            output = agent.parse_file(source)
            soup = BeautifulSoup(output.read_text(encoding="utf-8"), "lxml")
            generator = soup.select_one('meta[name="generator"]')
            self.assertIsNotNone(generator)
            self.assertIn("docling", generator["content"].lower())
            self.assertIn("测试报告", soup.get_text())
            image = soup.find("img")
            self.assertTrue(image["src"].startswith(f"{SERVER_BASE_URL}/file/{root.name}/media/"))
            self.assertIn(image["src"], source.with_suffix(".md").read_text(encoding="utf-8"))
