from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from bs4 import BeautifulSoup
from docling.datamodel.base_models import ConversionStatus
from docling_core.types.doc import DoclingDocument
from docx import Document
from langchain_core.messages import AIMessage
from PIL import Image

from app.shared.file.parser import SERVER_BASE_URL, convert_docx_to_html


class ConvertDocxToHtmlTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "document.DOCX"

    def test_keeps_text_images_merged_tables_and_reading_order(self) -> None:
        image = self.root / "figure.png"
        Image.new("RGB", (32, 20), "red").save(image)
        document = Document()
        document.add_heading("测试标题", level=1)
        paragraph = document.add_paragraph("前文面积66m")
        paragraph.add_run("2").font.superscript = True
        paragraph.add_run("。")
        document.add_picture(str(image))
        table = document.add_table(rows=3, cols=3)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "汇总"
        table.cell(0, 2).text = "说明"
        table.cell(1, 0).merge(table.cell(2, 0)).text = "费用"
        for row, values in [(1, ["项目A", "100"]), (2, ["项目B", "200"])]:
            for column, value in enumerate(values, start=1):
                table.cell(row, column).text = value
        document.add_paragraph("表后正文")
        document.save(self.source)
        original = self.source.read_bytes()
        vlm = MagicMock()
        vlm.__bool__.return_value = False
        with patch("requests.Session.post") as request:
            html = convert_docx_to_html(self.source, vlm=vlm)
        request.assert_not_called()
        vlm.to_langchain.assert_not_called()
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.source.with_suffix(".html").read_text(encoding="utf-8"), html)
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(soup.find("meta", charset=True)["charset"].upper(), "UTF-8")
        self.assertEqual(soup.find("sup").get_text(), "2")
        self.assertIsNotNone(soup.find(attrs={"colspan": "2"}))
        self.assertIsNotNone(soup.find(attrs={"rowspan": "2"}))
        picture = soup.find("img")
        self.assertEqual(picture["src"], f"{SERVER_BASE_URL}/media/000001.png")
        self.assertIsNone(soup.find("base"))
        self.assertEqual(soup.find("table")["src"], f"{SERVER_BASE_URL}/table/000001.html")
        with Image.open(self.root / "media/000001.png") as saved:
            self.assertEqual(saved.size, (32, 20))
        nodes = list(soup.body.descendants)
        before = next(node for node in nodes if isinstance(node, str) and "前文面积66m" in node)
        after = next(node for node in nodes if isinstance(node, str) and "表后正文" in node)
        self.assertLess(nodes.index(before), nodes.index(picture))
        self.assertLess(nodes.index(picture), nodes.index(soup.find("table")))
        self.assertLess(nodes.index(soup.find("table")), nodes.index(after))
        table_files = sorted((self.root / "table").glob("*.html"))
        self.assertEqual([path.name for path in table_files], ["000001.html"])
        table_html = table_files[0].read_text(encoding="utf-8")
        saved_table = BeautifulSoup(table_html, "html.parser")
        self.assertEqual(saved_table.find("table"), soup.find("table"))
        self.assertEqual(table_html, str(soup.find("table")))
        self.assertFalse(self.source.with_suffix(".json").exists())

    def test_existing_media_and_tables_are_preserved_and_numbering_continues(self) -> None:
        media = self.root / "media"
        media.mkdir()
        existing = media / "000003.png"
        Image.new("RGB", (32, 20), "blue").save(existing)
        original = existing.read_bytes()
        table_dir = self.root / "table"
        table_dir.mkdir()
        existing_table = table_dir / "000007.html"
        existing_table.write_text("previous", encoding="utf-8")
        document = Document()
        document.add_picture(str(existing))
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "项目"
        table.cell(0, 1).text = "金额"
        table.cell(1, 0).text = "新增表格"
        table.cell(1, 1).text = "100"
        document.save(self.source)
        html = convert_docx_to_html(self.source)
        self.assertEqual(existing.read_bytes(), original)
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(soup.find("img")["src"], f"{SERVER_BASE_URL}/media/000004.png")
        self.assertEqual(soup.find("table")["src"], f"{SERVER_BASE_URL}/table/000008.html")
        self.assertTrue((media / "000004.png").is_file())
        self.assertEqual(existing_table.read_text(encoding="utf-8"), "previous")
        self.assertIn("新增表格", (table_dir / "000008.html").read_text(encoding="utf-8"))

    def test_text_only_document_has_no_image_or_table_files(self) -> None:
        document = Document()
        document.add_paragraph("只有正文。")
        document.save(self.source)
        html = convert_docx_to_html(str(self.source))
        self.assertIn("只有正文。", html)
        self.assertEqual(list((self.root / "media").iterdir()), [])
        self.assertFalse((self.root / "table").exists())

    def test_invalid_input_and_partial_conversion_fail_explicitly(self) -> None:
        with self.assertRaises(ValueError):
            convert_docx_to_html(self.root / "document.pdf")
        with self.assertRaises(FileNotFoundError):
            convert_docx_to_html(self.source)
        self.source.write_bytes(b"test")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(
            status=ConversionStatus.PARTIAL_SUCCESS, errors=["incomplete"],
        )
        with patch("app.shared.file.parser.DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "转换不完整"):
                convert_docx_to_html(self.source)
        self.assertFalse(self.source.with_suffix(".html").exists())

    def test_missing_picture_is_skipped(self) -> None:
        self.source.write_bytes(b"test")
        document = DoclingDocument(name="缺失图片")
        document.add_picture()
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(
            status=ConversionStatus.SUCCESS, document=document,
        )
        with patch("app.shared.file.parser.DocumentConverter", return_value=converter):
            html = convert_docx_to_html(self.source)
        self.assertEqual(list((self.root / "media").glob("*.png")), [])
        self.assertEqual(self.source.with_suffix(".html").read_text(encoding="utf-8"), html)

    def test_vlm_content_goes_to_alt_and_tables_are_saved(self) -> None:
        image = self.root / "figure.png"
        Image.new("RGB", (32, 20), "red").save(image)
        document = Document()
        document.add_heading("生产分析", level=1)
        document.add_paragraph("图1 年度产量曲线")
        document.add_picture(str(image))
        document.add_paragraph("表1 年度产量统计")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "年度"
        table.cell(0, 1).text = "产量"
        table.cell(1, 0).text = "2022"
        table.cell(1, 1).text = "100"
        document.save(self.source)
        description = '图中文字："年度"，产量<100。\n单位：m³。'
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.return_value = AIMessage(content=description)
        html = convert_docx_to_html(self.source, vlm=vlm)
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(soup.find("img")["alt"], description)
        self.assertEqual(soup.find("img")["src"], f"{SERVER_BASE_URL}/media/000001.png")
        vlm.to_langchain.assert_called_once_with()
        self.assertEqual(vlm.to_langchain.return_value.invoke.call_count, 1)
        saved_table = BeautifulSoup((self.root / "table/000001.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(saved_table.find("table"), soup.find("table"))
        self.assertIn("2022", saved_table.get_text())
        self.assertIn("图1 年度产量曲线", soup.get_text())
        self.assertIn("表1 年度产量统计", soup.get_text())
        self.assertEqual(self.source.with_suffix(".html").read_text(encoding="utf-8"), html)

    def test_tables_are_saved_in_document_order(self) -> None:
        document = Document()
        document.add_paragraph("甲" * 700)
        for index in (1, 2):
            document.add_paragraph(f"表{index} 统计说明")
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "项目"
            table.cell(0, 1).text = "金额"
            table.cell(1, 0).text = f"ONLY_TABLE_{index}_DATA"
            table.cell(1, 1).text = str(index * 100)
            document.add_paragraph(f"表后说明{index}")
            if index == 1:
                document.add_paragraph("乙" * 700)
        document.save(self.source)
        soup = BeautifulSoup(convert_docx_to_html(self.source), "html.parser")
        tables = soup.find_all("table")
        self.assertEqual(len(tables), 2)
        for index, table in enumerate(tables, start=1):
            self.assertEqual(table["src"], f"{SERVER_BASE_URL}/table/{index:06d}.html")
            saved_table = BeautifulSoup((self.root / "table" / f"{index:06d}.html").read_text(encoding="utf-8"), "html.parser")
            self.assertEqual(saved_table.find("table"), table)
            self.assertIn(f"ONLY_TABLE_{index}_DATA", saved_table.get_text())

    def test_images_inside_tables_are_also_extracted(self) -> None:
        self.source = self.root / "表格 #1.DOCX"
        image = self.root / "figure.png"
        Image.new("RGB", (32, 20), "blue").save(image)
        document = Document()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "项目"
        table.cell(0, 1).text = "示意"
        table.cell(1, 0).text = "结构"
        table.cell(1, 1).paragraphs[0].add_run().add_picture(str(image))
        document.save(self.source)
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.return_value = AIMessage(content="结构示意图中的说明。")
        soup = BeautifulSoup(convert_docx_to_html(
            self.source,
            vlm=vlm,
            base_url="https://files.example/documents/0///",
        ), "html.parser")
        picture = soup.find("img")
        self.assertIsNotNone(picture.find_parent("table"))
        self.assertEqual(picture["alt"], "结构示意图中的说明。")
        self.assertEqual(picture["src"], "https://files.example/documents/0/media/000001.png")
        self.assertEqual(soup.find("table")["src"], "https://files.example/documents/0/table/000001.html")
        self.assertEqual(vlm.to_langchain.return_value.invoke.call_count, 1)
        table_path = self.root / "table/000001.html"
        saved_table = BeautifulSoup(table_path.read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(saved_table.find("img")["alt"], "结构示意图中的说明。")
        self.assertEqual(saved_table.find("img")["src"], picture["src"])
        self.assertEqual(saved_table.find("table")["src"], soup.find("table")["src"])
        self.assertEqual(table_path.read_text(encoding="utf-8"), str(soup.find("table")))

    def test_model_failures_propagate_without_overwriting_existing_html(self) -> None:
        image = self.root / "figure.png"
        Image.new("RGB", (32, 20), "red").save(image)
        document = Document()
        document.add_picture(str(image))
        document.save(self.source)
        output = self.source.with_suffix(".html")
        output.write_text("previous", encoding="utf-8")
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.side_effect = RuntimeError("识别失败")
        with self.assertRaisesRegex(RuntimeError, "识别失败"):
            convert_docx_to_html(self.source, vlm=vlm)
        self.assertEqual(output.read_text(encoding="utf-8"), "previous")
