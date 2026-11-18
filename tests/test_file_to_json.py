import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
from docling.pipeline.vlm_pipeline import VlmPipeline
from docling_core.types.doc import DescriptionMetaField, DocItemLabel, DoclingDocument, FloatingMeta, ImageRef, PictureMeta, Size, TableCell, TableData
from docx import Document
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from app.shared.file import parser


class FileToJsonTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.image = self.root / "figure.png"
        Image.new("RGB", (48, 32), "red").save(self.image)

    def check_output(self, source: Path, data: dict, *, table: bool = False, image: bool = False) -> None:
        output = self.root / "result" / f"{source.stem}.json"
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        DoclingDocument.load_from_json(output)
        if table:
            cells = [cell["text"] for item in data["tables"] for cell in item["data"]["table_cells"]]
            for expected in ("项目", "金额", "维修费", "100"):
                self.assertIn(expected, cells)
            for item in data["tables"]:
                file = item["meta"]["llmchat__file"]
                path = Path(file["uri"])
                self.assertEqual(file["mimetype"], "text/html")
                self.assertFalse(path.is_absolute())
                self.assertEqual((output.parent / path).resolve().parent, source.parent / "table")
                self.assertRegex(path.name, r"^\d{6}\.html$")
                html = (output.parent / path).read_text(encoding="utf-8")
                self.assertIn('<meta charset="utf-8">', html)
                self.assertIn("<table", html)
                for cell in item["data"]["table_cells"]:
                    self.assertIn(cell["text"], html)
        if image:
            images = [item["image"] for item in data["pictures"] if item.get("image")]
            self.assertTrue(images)
            for item in images:
                uri = Path(item["uri"])
                self.assertFalse(uri.is_absolute())
                self.assertFalse(str(uri).startswith("data:"))
                self.assertTrue((output.parent / uri).is_file())
                self.assertEqual((output.parent / uri).resolve().parent, source.parent / "media")
                self.assertRegex(uri.name, r"^\d{6}\.png$")

    def check_html_output(self, source: Path, convert, *, table: bool = False, image: bool = False, **kwargs) -> BeautifulSoup:
        output = self.root / "result" / f"{source.stem}.html"
        existing_tables = set((source.parent / "table").glob("*.html"))
        html = convert(source, output, **kwargs)
        self.assertEqual(html, output.read_text(encoding="utf-8"))
        soup = BeautifulSoup(html, "html.parser")
        self.assertIsNotNone(soup.html)
        if table:
            cells = [cell.get_text(strip=True) for cell in soup.select("td, th")]
            for expected in ("项目", "金额", "维修费", "100"):
                self.assertIn(expected, cells)
            tables = set((source.parent / "table").glob("*.html")) - existing_tables
            self.assertTrue(tables)
            for path in tables:
                self.assertRegex(path.name, r"^\d{6}\.html$")
        if image:
            pictures = soup.find_all("img")
            self.assertTrue(pictures)
            for picture in pictures:
                uri = Path(picture["src"])
                self.assertFalse(uri.is_absolute())
                self.assertFalse(str(uri).startswith("data:"))
                self.assertEqual((output.parent / uri).resolve().parent, source.parent / "media")
                self.assertRegex(uri.name, r"^\d{6}\.png$")
                self.assertTrue((output.parent / uri).is_file())
        return soup

    def test_docx_preserves_text_table_and_image(self) -> None:
        source = self.root / "word.DOCX"
        document = Document()
        document.add_heading("维修说明", level=1)
        document.add_paragraph("正文位于表格之前。")
        table = document.add_table(rows=2, cols=2)
        for cell, value in zip([cell for row in table.rows for cell in row.cells], ("项目", "金额", "维修费", "100")):
            cell.text = value
        document.add_picture(str(self.image))
        document.save(source)
        original = source.read_bytes()
        data = parser.convert_file_to_json(source, self.root / "result" / "word.json")
        self.check_output(source, data, table=True, image=True)
        self.assertIn("正文位于表格之前。", [item["text"] for item in data["texts"]])
        self.assertEqual(source.read_bytes(), original)
        html = self.check_html_output(source, parser.convert_docx_to_html, table=True, image=True)
        self.assertLess(html.get_text().index("正文位于表格之前。"), html.get_text().index("维修费"))
        self.assertEqual(source.read_bytes(), original)

    def test_xlsx_preserves_sheets_table_and_image(self) -> None:
        source = self.root / "workbook.xlsx"
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "维修费用"
        worksheet.append(["项目", "金额"])
        worksheet.append(["维修费", "100"])
        worksheet.add_image(ExcelImage(str(self.image)), "D1")
        workbook.create_sheet("备注").append(["第二个工作表"])
        workbook.save(source)
        workbook.close()
        data = parser.convert_xlsx_to_json(source, self.root / "result" / "workbook.json")
        self.check_output(source, data, table=True, image=True)
        self.assertIn("第二个工作表", json.dumps(data, ensure_ascii=False))
        html = self.check_html_output(source, parser.convert_xlsx_to_html, table=True, image=True)
        self.assertIn("第二个工作表", html.get_text())

    def test_pptx_preserves_slides_table_and_image(self) -> None:
        source = self.root / "slides.pptx"
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = "维修费用"
        table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
        for row in range(2):
            for column in range(2):
                table.cell(row, column).text = (("项目", "金额"), ("维修费", "100"))[row][column]
        slide.shapes.add_picture(str(self.image), Inches(6), Inches(2))
        second = presentation.slides.add_slide(presentation.slide_layouts[5])
        second.shapes.title.text = "第二页"
        presentation.save(source)
        data = parser.convert_pptx_to_json(source, self.root / "result" / "slides.json")
        self.check_output(source, data, table=True, image=True)
        self.assertEqual(len(data["pages"]), 2)
        self.assertIn("第二页", [item["text"] for item in data["texts"]])
        html = self.check_html_output(source, parser.convert_pptx_to_html, table=True, image=True)
        self.assertLess(html.get_text().index("维修费用"), html.get_text().index("第二页"))

    def test_html_and_markdown_preserve_table_and_relative_image(self) -> None:
        sources = (
            ("web.html", "<html><body><h1>维修说明</h1><p>表格前正文</p><table><tr><th>项目</th><th>金额</th></tr><tr><td>维修费</td><td>100</td></tr></table><img src=\"figure.png\"><p>图片后正文</p></body></html>", parser.convert_html_to_json),
            ("notes.md", "# 维修说明\n\n表格前正文\n\n| 项目 | 金额 |\n| --- | --- |\n| 维修费 | 100 |\n\n![图片](figure.png)\n\n图片后正文\n", parser.convert_markdown_to_json),
        )
        for name, content, convert in sources:
            with self.subTest(format=name):
                source = self.root / name
                source.write_text(content, encoding="utf-8")
                data = convert(source, self.root / "result" / f"{source.stem}.json")
                self.check_output(source, data, table=True, image=True)
                texts = [item["text"] for item in data["texts"]]
                self.assertLess(texts.index("表格前正文"), texts.index("图片后正文"))
                html_convert = parser.convert_html_to_html if source.suffix == ".html" else parser.convert_markdown_to_html
                html = self.check_html_output(source, html_convert, table=True, image=True)
                self.assertLess(html.get_text().index("表格前正文"), html.get_text().index("图片后正文"))

    def test_csv_and_text_support_explicit_chinese_encoding(self) -> None:
        csv = self.root / "costs.csv"
        csv.write_text("项目,金额\n维修费,100\n", encoding="gbk")
        data = parser.convert_csv_to_json(csv, self.root / "result" / "costs.json", encoding="gbk")
        self.check_output(csv, data, table=True)
        self.check_html_output(csv, parser.convert_csv_to_html, table=True, encoding="gbk")
        text = self.root / "plain.txt"
        text.write_text("维修费处理说明。\n\n最后一段。", encoding="gbk")
        data = parser.convert_text_to_json(text, self.root / "result" / "plain.json", encoding="gbk")
        self.check_output(text, data)
        self.assertEqual([item["text"] for item in data["texts"]], ["维修费处理说明。", "最后一段。"])
        html = self.check_html_output(text, parser.convert_text_to_html, encoding="gbk")
        self.assertLess(html.get_text().index("维修费处理说明。"), html.get_text().index("最后一段。"))

    def test_image_uses_image_backend_with_optional_vlm(self) -> None:
        document = DoclingDocument(name="图片解析")
        document.add_text(label=DocItemLabel.TEXT, text="维修费")
        document.add_page(page_no=1, size=Size(width=48, height=32), image=ImageRef.from_pil(Image.open(self.image), dpi=72))
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
        for model, pipeline in ((None, StandardPdfPipeline), (vlm, VlmPipeline)):
            with self.subTest(vlm=model is not None):
                with patch.object(parser, "DocumentConverter", return_value=converter) as factory:
                    data = parser.convert_file_to_json(self.image, self.root / "result" / "figure.json", vlm=model, page_range=(1, 1))
                self.check_output(self.image, data)
                option = factory.call_args.kwargs["format_options"][InputFormat.IMAGE]
                self.assertIsInstance(option, parser.ImageFormatOption)
                self.assertIs(option.pipeline_cls, pipeline)
                self.assertEqual(option.pipeline_options.enable_remote_services, model is not None)
                converter.convert.assert_called_with(self.image.resolve(), page_range=(1, 1))

    def test_pdf_table_files_preserve_spans_caption_and_metadata_in_both_pipelines(self) -> None:
        source = self.root / "source.pdf"
        source.write_bytes(b"PDF input for the mocked converter")
        document = DoclingDocument(name="合并单元格")
        caption = document.add_text(label=DocItemLabel.CAPTION, text="维修费用表")
        cells = [
            TableCell(text="费用汇总", column_header=True, col_span=3, start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=3),
            TableCell(text="汽车", row_span=2, start_row_offset_idx=1, end_row_offset_idx=3, start_col_offset_idx=0, end_col_offset_idx=1),
            TableCell(text="维修费", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=1, end_col_offset_idx=2),
            TableCell(text="<100&", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=2, end_col_offset_idx=3),
            TableCell(text="保养费", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=1, end_col_offset_idx=2),
            TableCell(text="200", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=2, end_col_offset_idx=3),
        ]
        table = document.add_table(data=TableData(num_rows=3, num_cols=3, table_cells=cells), caption=caption)
        table.meta = FloatingMeta()
        table.meta.set_custom_field(namespace="source", name="remark", value="保留原有元数据")
        document.add_picture(image=ImageRef.from_pil(Image.new("RGB", (48, 32), "red"), dpi=72))
        original = table.data.model_dump(mode="json")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
        for model in (None, vlm):
            with self.subTest(vlm=model is not None):
                if model is not None:
                    document.pictures[0].meta = PictureMeta(description=DescriptionMetaField(text="独立图片识别结果", created_by="vision-model"))
                output = self.root / f"pdf-{model is not None}.json"
                with patch.object(parser, "DocumentConverter", return_value=converter):
                    data = parser.convert_pdf_to_json(source, output, vlm=model)
                loaded = DoclingDocument.load_from_json(output)
                self.assertEqual(loaded.tables[0].data.model_dump(mode="json"), original)
                self.assertEqual(data["tables"][0]["meta"]["source__remark"], "保留原有元数据")
                uri = Path(data["tables"][0]["meta"]["llmchat__file"]["uri"])
                self.assertEqual((output.parent / uri).resolve().parent, source.parent / "table")
                self.assertEqual((output.parent / data["pictures"][0]["image"]["uri"]).resolve().parent, source.parent / "media")
                self.assertRegex(uri.name, r"^\d{6}\.html$")
                html = (output.parent / uri).read_text(encoding="utf-8")
                for expected in ('colspan="3"', 'rowspan="2"', "维修费用表", "&lt;100&amp;"):
                    self.assertIn(expected, html)

    def test_sources_share_directories_without_overwriting_each_others_tables(self) -> None:
        outputs = []
        for name, text in (("first", "第一份表格"), ("second", "第二份表格")):
            source = self.root / f"{name}.pdf"
            source.write_bytes(b"PDF input for the mocked converter")
            document = DoclingDocument(name=name)
            document.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[
                TableCell(text=text, start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1),
            ]))
            converter = Mock()
            converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
            output = self.root / "nested" / f"{name}.json"
            with patch.object(parser, "DocumentConverter", return_value=converter):
                data = parser.convert_pdf_to_json(source, output)
            table = (output.parent / data["tables"][0]["meta"]["llmchat__file"]["uri"]).resolve()
            self.assertEqual(table.parent, self.root / "table")
            outputs.append((table, text))
        self.assertNotEqual(outputs[0][0], outputs[1][0])
        self.assertEqual([path.name for path, text in outputs], ["000001.html", "000002.html"])
        for path, text in outputs:
            self.assertIn(text, path.read_text(encoding="utf-8"))

    def test_validation_rejects_wrong_format_and_page_range_on_native_formats(self) -> None:
        with patch.object(parser, "DocumentConverter") as converter:
            for convert in (parser.convert_docx_to_json, parser.convert_xlsx_to_json, parser.convert_pptx_to_json, parser.convert_html_to_json, parser.convert_markdown_to_json, parser.convert_text_to_json, parser.convert_csv_to_json):
                with self.subTest(convert=convert.__name__), self.assertRaises(ValueError):
                    convert(self.image)
            with self.assertRaises(ValueError):
                parser.convert_file_to_json(self.root / "input.doc")
            with self.assertRaises(ValueError):
                parser.convert_file_to_json(self.root / "input.xlsx", page_range=(1, 1))
            converter.assert_not_called()
