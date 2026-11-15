from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from bs4 import BeautifulSoup
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
from markdown_it import MarkdownIt
from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetImage
from PIL import Image
from pptx import Presentation
from pptx.chart.data import ChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
import pymupdf as fitz

from app.shared.file import parser


class ContentOrderTests(TestCase):

    def setUp(self) -> None:
        self.enterContext(patch.object(parser, "_converter", side_effect=AssertionError("Model pipeline must not run")))
        self.directory = self.enterContext(TemporaryDirectory())
        self.root = Path(self.directory)
        self.red = self._picture("red")
        self.blue = self._picture("blue")

    def _picture(self, color: str) -> bytes:
        stream = BytesIO()
        Image.new("RGB", (24, 16), color).save(stream, format="PNG")
        return stream.getvalue()

    def _parse(self, source: Path) -> tuple[BeautifulSoup, str]:
        output = self.root / source.suffix[1:] / "result.md"
        converters = {
            ".docx": parser.convert_docx_to_html,
            ".xlsx": parser.convert_xlsx_to_html,
            ".pptx": parser.convert_pptx_to_html,
            ".pdf": parser.convert_pdf_to_html,
            ".png": parser.convert_image_to_html,
            ".md": parser.convert_text_file_to_html,
            ".txt": parser.convert_text_file_to_html,
        }
        html = converters[source.suffix](source, save_path=output.with_suffix(".html"))
        markdown = "\n\n".join(parser.convert_html_to_markdown_list(html))
        output.write_text(markdown, encoding="utf-8")
        return BeautifulSoup(output.with_suffix(".html").read_text(encoding="utf-8"), "lxml"), markdown

    @skipUnless(hasattr(Image.core, "drawwmf"), "Windows native metafile renderer required")
    def test_vector_logical_size_does_not_allocate_an_unbounded_bitmap(self) -> None:
        header = struct.pack(
            "<II4i4iIIIIHHIII2i2iIII2i", 1, 108, 0, 0, 300000, 300000,
            0, 0, 3000000, 3000000, 0x464D4520, 0x10000, 152, 3,
            1, 0, 0, 0, 0, 1024, 768, 270, 203, 0, 0, 0, 270000, 203000,
        )
        data = header + struct.pack("<II4i", 43, 24, 50000, 50000, 250000, 250000)
        data += struct.pack("<IIIII", 14, 20, 0, 16, 20)
        tag = BeautifulSoup(parser._office_image_html(data, self.root, "vector"), "html.parser").img
        self.assertEqual(tag["data-source-sha256"], sha256(data).hexdigest())
        with Image.open(tag["src"]) as image:
            self.assertLessEqual(max(image.size), 4096)
            self.assertEqual(image.width, image.height)
            self.assertEqual(image.getextrema()[0], (0, 255))

    def test_pdf_grid_does_not_remove_text_crossing_its_boundary(self) -> None:
        source = self.root / "grid.pdf"
        with fitz.open() as document:
            page = document.new_page(width=400, height=300)
            for x in (100, 200, 300):
                page.draw_line((x, 50), (x, 200))
            for y in (50, 100, 150, 200):
                page.draw_line((100, y), (300, y))
            page.insert_text((60, 80), "Text crossing grid boundary")
            page.insert_text((110, 130), "Row A")
            page.insert_text((210, 130), "42")
            self.assertTrue(page.find_tables(strategy="lines_strict").tables)
            document.save(source)
        soup, markdown = self._parse(source)
        self.assertIn("Text crossing grid boundary", soup.get_text())
        self.assertIn("Text crossing grid boundary", markdown)
        self.assertIn("Row A", soup.get_text())
        self.assertIn("42", soup.get_text())

    def test_pdf_text_without_trace_metadata_is_preserved(self) -> None:
        source = self.root / "trace.pdf"
        with fitz.open() as document:
            document.new_page().insert_text((72, 72), "Keep this text")
            document.save(source)
        with patch.object(fitz.Page, "get_texttrace", return_value=[]):
            soup, _ = self._parse(source)
        self.assertIn("Keep this text", soup.get_text())

    def test_markdown_preserves_literal_numbering_math_and_angle_brackets(self) -> None:
        html = '<p>1. 第一项</p><p>2) 第二项</p><p>50*50*0.5 &lt;tag&gt; &amp; value_x</p>'
        markdown = "\n\n".join(parser.convert_html_to_markdown_list(html))
        rendered = BeautifulSoup(MarkdownIt("commonmark", {"html": True}).render(markdown), "lxml")
        self.assertEqual(rendered.get_text().splitlines(), ["1. 第一项", "2) 第二项", "50*50*0.5 <tag> & value_x"])

    def test_pdf_markdown_preserves_numeric_content_near_page_bottom(self) -> None:
        source = self.root / "bottom.pdf"
        with fitz.open() as document:
            page = document.new_page(width=400, height=300)
            page.insert_text((50, 285), "12345")
            document.save(source)
        _, markdown = self._parse(source)
        self.assertIn("12345", markdown)

    def test_pdf_preserves_a_single_vector_curve_beside_a_table(self) -> None:
        with fitz.open() as document:
            page = document.new_page(width=500, height=300)
            page.draw_bezier((30, 220), (100, 20), (200, 20), (300, 220), color=(0, 0, 1), width=3)
            html = parser._pdf_vector_image_html(0, page, self.root, [fitz.Rect(350, 50, 480, 220)])
        image = BeautifulSoup(html, "html.parser").img
        self.assertIsNotNone(image)
        with Image.open(self.root / Path(image["src"]).name) as bitmap:
            self.assertGreater(bitmap.getchannel("A").getextrema()[1], 0)
            self.assertEqual(bitmap.convert("RGB").getextrema()[2][1], 255)

    def test_reparsing_an_image_updates_its_exported_content(self) -> None:
        source = self.root / "picture.png"
        source.write_bytes(self.red)
        soup, _ = self._parse(source)
        exported = self.root / "png" / soup.img["src"]
        self.assertEqual(exported.read_bytes(), self.red)
        source.write_bytes(self.blue)
        self._parse(source)
        self.assertEqual(exported.read_bytes(), self.blue)

    def test_word_preserves_inline_text_images_and_vml_order(self) -> None:
        document = Document()
        paragraph = document.add_paragraph("文字之前")
        paragraph.add_run().add_picture(BytesIO(self.red))
        paragraph.add_run("文字中间 <account>")
        reference, _ = document.part.get_or_add_image(BytesIO(self.blue))
        picture = OxmlElement("w:pict")
        data = etree.SubElement(picture, "{urn:schemas-microsoft-com:vml}imagedata")
        data.set(qn("r:id"), reference)
        paragraph.add_run()._r.append(picture)
        paragraph.add_run("文字之后")
        superscript = document.add_paragraph("10").add_run("4")
        superscript.font.superscript = True
        source = self.root / "inline.docx"
        document.save(source)
        soup, markdown = self._parse(source)
        paragraph = soup.find("p")
        events = [node.get("data-source-sha256") if getattr(node, "name", None) == "img" else str(node) for node in paragraph.children]
        self.assertEqual(events, ["文字之前", sha256(self.red).hexdigest(), "文字中间 <account>", sha256(self.blue).hexdigest(), "文字之后"])
        self.assertEqual(soup.find("sup").get_text(), "4")
        self.assertIn("&lt;account&gt;", markdown)

    def test_word_selects_one_alternate_content_branch(self) -> None:
        document = Document()
        run = document.add_paragraph("图片").add_run()
        picture = run.add_picture(BytesIO(self.red))
        drawing = picture._inline.getparent()
        reference = drawing.xpath(".//a:blip")[0].get(qn("r:embed"))
        namespace = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
        alternate = etree.Element(namespace + "AlternateContent")
        choice = etree.SubElement(alternate, namespace + "Choice", Requires="wps")
        choice.append(drawing)
        fallback = etree.SubElement(alternate, namespace + "Fallback")
        data = etree.SubElement(fallback, "{urn:schemas-microsoft-com:vml}imagedata")
        data.set(qn("r:id"), reference)
        run._r.append(alternate)
        source = self.root / "alternate.docx"
        document.save(source)
        soup, _ = self._parse(source)
        self.assertEqual(len(soup.select("img")), 1)

    def test_word_keeps_nested_tables_between_surrounding_paragraphs(self) -> None:
        document = Document()
        document.add_paragraph("正文之前")
        cell = document.add_table(rows=1, cols=1).cell(0, 0)
        cell.paragraphs[0].text = "单元格之前"
        cell.add_table(rows=1, cols=1).cell(0, 0).text = "嵌套表格"
        cell.add_paragraph("单元格之后")
        document.add_paragraph("正文之后")
        source = self.root / "nested.docx"
        document.save(source)
        soup, _ = self._parse(source)
        self.assertEqual(soup.body.get_text("|", strip=True), "正文之前|单元格之前|嵌套表格|单元格之后|正文之后")
        self.assertEqual(len(soup.select("table")), 2)

    def test_ppt_grouped_images_follow_visual_order_and_never_overwrite(self) -> None:
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        group = slide.shapes.add_group_shape()
        group.shapes.add_picture(BytesIO(self.blue), 0, 1500000)
        group.shapes.add_picture(BytesIO(self.red), 0, 700000)
        slide.shapes.add_textbox(0, 0, 3000000, 300000).text = "顶部标题 <account>"
        source = self.root / "grouped.pptx"
        slides.save(source)
        soup, _ = self._parse(source)
        images = soup.select("img")
        self.assertEqual([image["data-source-sha256"] for image in images], [sha256(self.red).hexdigest(), sha256(self.blue).hexdigest()])
        self.assertIn("顶部标题 <account>", soup.get_text())
        blocks = parser.split_html_to_list(str(soup))
        self.assertIn("顶部标题", blocks[1])
        first_urls = [image["src"] for image in images]
        rebuilt, _ = self._parse(source)
        self.assertEqual(first_urls, [image["src"] for image in rebuilt.select("img")])

    def test_ppt_three_dimensional_chart_retains_series_and_points(self) -> None:
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        data = ChartData()
        data.categories = ["甲", "乙"]
        data.add_series("成本 <account>", (1.25, 0))
        chart = slide.shapes.add_chart(XL_CHART_TYPE.PIE, 0, 0, 4000000, 3000000, data).chart
        chart._chartSpace.xpath(".//c:pieChart")[0].tag = "{http://schemas.openxmlformats.org/drawingml/2006/chart}pie3DChart"
        source = self.root / "chart.pptx"
        slides.save(source)
        soup, _ = self._parse(source)
        self.assertIn("成本 <account>", soup.get_text())
        rows = [[cell.get_text() for cell in row.find_all("td")] for row in soup.select("table.chart-data tr")]
        self.assertEqual(rows, [["分类", "值"], ["甲", "1.25"], ["乙", "0"]])

    def test_ppt_scatter_chart_retains_xy_pairs(self) -> None:
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        data = XyChartData()
        series = data.add_series("井点")
        series.add_data_point(1, 2.5)
        series.add_data_point(3, 4.5)
        slide.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, 0, 0, 4000000, 3000000, data)
        source = self.root / "scatter.pptx"
        slides.save(source)
        soup, _ = self._parse(source)
        rows = [[cell.get_text() for cell in row.find_all("td")] for row in soup.select("table.chart-data tr")]
        self.assertEqual(rows[0], ["X", "Y"])
        self.assertEqual([[float(value) for value in row] for row in rows[1:]], [[1, 2.5], [3, 4.5]])

    def test_chart_percentages_retain_display_units_and_raw_values(self) -> None:
        slides = Presentation()
        slide = slides.slides.add_slide(slides.slide_layouts[6])
        data = ChartData()
        data.categories = ["甲"]
        data.add_series("比例", (0.25,))
        chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, 4000000, 3000000, data).chart
        chart._chartSpace.xpath(".//c:val/c:numRef/c:numCache/c:formatCode")[0].text = "0.0%"
        source = self.root / "percent.pptx"
        slides.save(source)
        soup, _ = self._parse(source)
        value = soup.select_one('td[data-raw-value="0.25"]')
        self.assertEqual(value.get_text(), "25%")
        self.assertEqual(value["data-number-format"], "0.0%")

    def test_excel_preserves_merge_formula_zero_and_anchored_images(self) -> None:
        workbook = Workbook()
        sheet = workbook.active
        sheet["A1"] = "首行"
        sheet["B1"] = "合并标题"
        sheet.merge_cells("B1:C1")
        sheet["A2"] = "原文 <account> & 成本"
        sheet.append([0, False, "=SUM(A3,2)"])
        sheet["D3"] = 0.25
        sheet["D3"].number_format = "0.0%"
        red = SheetImage(BytesIO(self.red))
        blue = SheetImage(BytesIO(self.blue))
        sheet.add_image(red, "A4")
        sheet.add_image(blue, "E2")
        source = self.root / "sheet.xlsx"
        workbook.save(source)
        workbook.close()
        soup, _ = self._parse(source)
        self.assertEqual(soup.find("td", colspan="2").get_text(), "合并标题")
        self.assertIn("原文 <account> & 成本", soup.get_text())
        self.assertIn("=SUM(A3,2)", soup.get_text())
        self.assertIn("25%", soup.get_text())
        row = soup.select('tr[data-row="3"]')[0]
        self.assertEqual([cell.get_text() for cell in row.find_all("td")][:2], ["0", "False"])
        self.assertEqual([image["data-source-sha256"] for image in soup.select("img")], [sha256(self.blue).hexdigest(), sha256(self.red).hexdigest()])

    def test_markdown_blocks_and_plain_text_remain_in_source_order(self) -> None:
        source = self.root / "source.md"
        source.write_text("# 标题\n\n段落之前\n\n| 列 | 值 |\n|---|---|\n| 甲 | 1 |\n\n段落之后", encoding="utf-8")
        soup, _ = self._parse(source)
        self.assertEqual([tag.name for tag in soup.body.find_all(recursive=False)], ["h1", "p", "table", "p"])
        text = self.root / "source.txt"
        text.write_text("# 原文 <account>\n第二行", encoding="utf-8")
        soup, _ = self._parse(text)
        self.assertEqual(soup.pre.get_text(), "# 原文 <account>\n第二行")
