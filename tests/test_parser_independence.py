from __future__ import annotations

import builtins
import importlib.util
from inspect import signature
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from zipfile import ZipFile

from bs4 import BeautifulSoup
from docling.datamodel.base_models import ConversionStatus
from docx import Document
from PIL import Image
from openpyxl import Workbook
from pptx import Presentation
import pymupdf as fitz

from app.shared.file import parser_v1
from app.shared.file import parser as function_parser
from app.shared.file.parser import (
    convert_file_to_html,
    convert_file_to_markdown,
    convert_html_to_markdown_list,
    prepared_docx,
    repair_png_checksums,
    split_html_to_list,
)


class ParserFunctionTests(TestCase):

    def setUp(self) -> None:
        for module in (parser_v1,):
            for name, value in vars(module).items():
                if callable(value) and getattr(value, "__module__", None) == module.__name__:
                    self.enterContext(patch.object(
                        module,
                        name,
                        side_effect=AssertionError(f"Old parser must not run: {module.__name__}.{name}"),
                    ))
        stream = BytesIO()
        Image.new("RGB", (24, 16), (12, 87, 143)).save(stream, format="PNG")
        self.png = stream.getvalue()

    def _damaged_png(self) -> bytes:
        data = bytearray(self.png)
        offset = 8
        while offset + 12 <= len(data):
            length = struct.unpack_from(">I", data, offset)[0]
            if data[offset + 4:offset + 8] == b"IDAT":
                data[offset + 8 + length - 1] ^= 1
                return bytes(data)
            offset += length + 12
        raise AssertionError("PNG fixture has no IDAT chunk")

    def test_html_and_markdown_preserve_existing_structure(self) -> None:
        html = (
            '<body>开头 &lt;tag&gt;<div class="page">'
            '<p><strong>储量：</strong>10<sup>4</sup>t，K<sub>b</sub></p>'
            '<table><tr><td rowspan="2">I</td><td>12</td></tr>'
            '<tr><td>34</td></tr></table></div>结尾</body>'
        )
        fragments = split_html_to_list(html)
        self.assertEqual(len(fragments), 4)
        self.assertEqual(fragments[0], "开头 &lt;tag&gt;")
        self.assertEqual(fragments[-1], "结尾")
        markdown = convert_html_to_markdown_list(html)
        combined = "\n\n".join(markdown)
        self.assertIn('<td rowspan="2">I</td>', combined)
        self.assertIn("10<sup>4</sup>t", combined)
        self.assertIn("<strong>储量：</strong>", combined)

    def test_png_and_docx_repair_preserve_pixels_and_source(self) -> None:
        corrupt = self._damaged_png()
        recovered = repair_png_checksums(corrupt)
        with Image.open(BytesIO(self.png)) as expected, Image.open(BytesIO(recovered)) as actual:
            self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual(repair_png_checksums(self.png), self.png)
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.docx")
            with ZipFile(source, "w") as archive:
                archive.writestr("word/document.xml", "<document>原文</document>")
                archive.writestr("word/media/image.png", corrupt)
            original = source.read_bytes()
            with prepared_docx(source) as prepared:
                self.assertNotEqual(prepared, source)
                with ZipFile(prepared) as archive:
                    with Image.open(BytesIO(archive.read("word/media/image.png"))) as image:
                        image.load()
                        self.assertEqual(image.getpixel((0, 0)), (12, 87, 143))
                self.assertEqual(source.read_bytes(), original)
            self.assertFalse(prepared.exists())
            self.assertEqual(source.read_bytes(), original)

    def test_docx_markdown_export_keeps_local_media_and_table_data(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.docx"
            output = root / "export/report.md"
            document = Document()
            document.add_heading("测试文档", level=1)
            document.add_paragraph("原生文字")
            table = document.add_table(rows=2, cols=2)
            for row, values in zip(table.rows, (("年度", "产量"), ("2025", "12.3"))):
                for cell, value in zip(row.cells, values):
                    cell.text = value
            document.add_picture(BytesIO(self.png))
            document.save(source)
            original = source.read_bytes()
            markdown = convert_file_to_markdown(
                file_path=source,
                save_path=output,
                image_base_url="https://files.example/media/",
            )
            html = BeautifulSoup(output.with_suffix(".html").read_text(encoding="utf-8"), "lxml")
            self.assertIn("原生文字", markdown)
            self.assertEqual(output.read_text(encoding="utf-8"), markdown)
            self.assertEqual([cell.get_text() for cell in html.select("td, th")], ["年度", "产量", "2025", "12.3"])
            image = html.find("img")
            self.assertTrue(image["src"].startswith("https://files.example/media/"))
            self.assertTrue((output.parent / "media" / Path(image["src"]).name).is_file())
            self.assertFalse(list(output.parent.glob(".docling-*")))
            self.assertEqual(source.read_bytes(), original)

    def test_native_pdf_and_paragraph_conversion_do_not_call_models(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.pdf")
            output = Path(directory, "export/result.html")
            with fitz.open() as document:
                page = document.new_page()
                page.insert_text((40, 60), "Native PDF paragraph.")
                page.insert_image(fitz.Rect(40, 90, 160, 170), stream=self.png)
                page.insert_image(fitz.Rect(200, 90, 320, 170), stream=self.png)
                for x in (40, 140, 240):
                    page.draw_line((x, 220), (x, 280))
                for y in (220, 250, 280):
                    page.draw_line((40, y), (240, y))
                for point, text in (((50, 240), "One"), ((150, 240), "Two"), ((50, 270), "Three"), ((150, 270), "Four")):
                    page.insert_text(point, text)
                document.save(source)
            convert = function_parser.convert_pdf_to_html
            with patch.object(function_parser, "_converter", side_effect=AssertionError("Models must not run")):
                html = convert(
                    file_path=source,
                    save_path=output,
                )
            fragments = convert_html_to_markdown_list(html)
            self.assertIn("Native PDF paragraph.", "\n".join(fragments))
            soup = BeautifulSoup(html, "lxml")
            images = soup.select("img[data-image]")
            self.assertEqual(len(images), 2)
            self.assertTrue(all((output.parent / image["src"]).is_file() for image in images))
            self.assertEqual([cell.get_text() for cell in soup.select("td")], ["One", "Two", "Three", "Four"])
            self.assertEqual(output.read_text(encoding="utf-8"), html)

    def test_native_formats_export_without_old_parsers_or_docling_pipeline(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            word = root / "source.docx"
            document = Document()
            document.add_heading("原生 Word", level=1)
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).merge(table.cell(0, 1)).text = "合并表头"
            table.cell(1, 0).text = "年度"
            table.cell(1, 1).text = "2025"
            document.add_picture(BytesIO(self.png))
            document.save(word)
            workbook = Workbook()
            workbook.active.append(["年度", "产量"])
            workbook.active.append([2025, 12.3])
            sheet = root / "source.xlsx"
            workbook.save(sheet)
            workbook.close()
            slides = Presentation()
            slide = slides.slides.add_slide(slides.slide_layouts[6])
            slide.shapes.add_textbox(0, 0, 2000000, 500000).text = "原生幻灯片"
            slide.shapes.add_picture(BytesIO(self.png), 0, 600000)
            presentation = root / "source.pptx"
            slides.save(presentation)
            image = root / "source.png"
            image.write_bytes(self.png)
            markdown = root / "source.md"
            markdown.write_text("# 原生标题\n正文", encoding="utf-8")
            cases = ((word, "原生 Word"), (sheet, "12.3"), (presentation, "原生幻灯片"), (image, ""), (markdown, "原生标题"))
            converters = {
                ".docx": function_parser.convert_docx_to_html,
                ".xlsx": function_parser.convert_xlsx_to_html,
                ".pptx": function_parser.convert_pptx_to_html,
                ".png": function_parser.convert_image_to_html,
                ".md": function_parser.convert_text_file_to_html,
            }
            with patch.object(function_parser, "_converter", side_effect=AssertionError("Docling pipeline must not run")):
                for source, expected in cases:
                    with self.subTest(format=source.suffix):
                        original = source.read_bytes()
                        output = root / source.suffix[1:] / "report.html"
                        html = converters[source.suffix](source, save_path=output)
                        soup = BeautifulSoup(html, "lxml")
                        self.assertIn(expected, soup.get_text())
                        self.assertEqual(output.read_text(encoding="utf-8"), html)
                        self.assertTrue(all((output.parent / tag["src"]).is_file() for tag in soup.select("img")))
                        self.assertEqual(source.read_bytes(), original)
                        if source == word:
                            self.assertEqual(soup.find("td")["colspan"], "2")
                            self.assertEqual(len(soup.select("img")), 1)

    def test_module_loads_without_application_imports(self) -> None:
        path = Path(__file__).resolve().parents[1] / "app/shared/file/parser.py"
        specification = importlib.util.spec_from_file_location("standalone_parser", path)
        module = importlib.util.module_from_spec(specification)
        import_module = builtins.__import__

        def independent_import(name, *args, **kwargs):
            if name == "app" or name.startswith("app."):
                raise AssertionError(f"Application import is not allowed: {name}")
            return import_module(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=independent_import):
            specification.loader.exec_module(module)
            self.assertEqual(module.split_html_to_list("<p>正文</p>"), ["<p>正文</p>"])
            self.assertEqual(module.repair_png_checksums(self.png), self.png)

    def test_output_paths_keep_source(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.docx")
            source.write_bytes(b"source")
            with self.assertRaises(ValueError):
                convert_file_to_html(source, save_path=source)
            with self.assertRaises(ValueError):
                convert_file_to_markdown(source, save_path=source)
            self.assertEqual(source.read_bytes(), b"source")

    def test_incomplete_conversion_does_not_replace_existing_html(self) -> None:
        results = (
            SimpleNamespace(status=ConversionStatus.FAILURE, errors=[]),
            SimpleNamespace(status=ConversionStatus.PARTIAL_SUCCESS, errors=[]),
        )
        with TemporaryDirectory() as directory:
            source = Path(directory, "source.docx")
            Document().save(source)
            output = Path(directory, "report.html")
            output.write_text("previous", encoding="utf-8")
            for result in results:
                with self.subTest(status=result.status):
                    converter = Mock()
                    converter.convert.return_value = result
                    convert = convert_file_to_html
                    with patch.object(function_parser, "_converter", return_value=converter):
                        with self.assertRaises(ValueError):
                            convert(source, save_path=output)
                    self.assertEqual(output.read_text(encoding="utf-8"), "previous")
            self.assertFalse((output.parent / "media").exists())

    def test_all_formats_share_the_docling_entry_without_native_dispatch(self) -> None:
        self.assertNotIn("backend", signature(convert_file_to_html).parameters)
        converter = Mock()
        document = Mock(pictures=[])
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)

        def save(path, **kwargs):
            path.write_text("<html><body><p>Docling result</p></body></html>", encoding="utf-8")

        document.save_as_html.side_effect = save
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for suffix in (".pdf", ".docx", ".xlsx", ".pptx", ".md", ".txt", ".png", ".csv"):
                with self.subTest(suffix=suffix):
                    source = root / ("source" + suffix)
                    if suffix == ".docx":
                        Document().save(source)
                    else:
                        source.write_bytes(b"source")
                    with patch.object(function_parser, "_converter", return_value=converter) as factory:
                        for name in ("convert_docx_to_html", "convert_pdf_to_html", "convert_xlsx_to_html", "convert_pptx_to_html", "convert_image_to_html", "convert_text_file_to_html"):
                            self.enterContext(patch.object(function_parser, name, side_effect=AssertionError("Native dispatch must not run")))
                        html = convert_file_to_html(source, save_path=root / suffix[1:] / "result.html")
                    factory.assert_called_once_with()
                    self.assertIn("Docling result", html)
            self.assertEqual(converter.convert.call_count, 8)

    def test_docling_converter_uses_library_defaults(self) -> None:
        function_parser._converter.cache_clear()
        self.addCleanup(function_parser._converter.cache_clear)
        with patch.object(function_parser, "DocumentConverter") as factory:
            converter = function_parser._converter()
            self.assertIs(converter, function_parser._converter())
        factory.assert_called_once_with()
        for function in (convert_file_to_html, convert_file_to_markdown):
            for parameter in ("vlm", "prompt", "temperature", "max_tokens"):
                self.assertNotIn(parameter, signature(function).parameters)
