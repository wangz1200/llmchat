import base64
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from docling_core.types.doc import DoclingDocument
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as ExcelImage
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
from requests import Response

from app.shared.file import parser


class DocumentPictureDescriptionTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.image = self.root / "figure.png"
        Image.new("RGB", (48, 32), "red").save(self.image)
        self.vlm = Mock(url="https://models.example/v1/", key="test-key", model="custom-vision", max_tokens=4096)
        self.description = "图片中的维修流程：登记 → 审批 → 维修。\n\n| 图片项目 | 图片金额 |\n| --- | --- |\n| 图片维修费 | 100元 |"

    def sources(self) -> list[tuple[Path, str]]:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["项目", "金额"])
        sheet.append(["维修费", "100"])
        sheet.add_image(ExcelImage(str(self.image)), "D1")
        xlsx = self.root / "workbook.xlsx"
        workbook.save(xlsx)
        workbook.close()

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = "维修资料"
        table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
        for row, values in enumerate((("项目", "金额"), ("维修费", "100"))):
            for column, value in enumerate(values):
                table.cell(row, column).text = value
        slide.shapes.add_picture(str(self.image), Inches(6), Inches(2))
        pptx = self.root / "slides.pptx"
        presentation.save(pptx)

        html = self.root / "web.html"
        html.write_text(
            '<html><body><h1>维修资料</h1><table><tr><th>项目</th><th>金额</th></tr>'
            '<tr><td>维修费</td><td>100</td></tr></table><img src="figure.png"></body></html>',
            encoding="utf-8",
        )
        markdown = "# 维修资料\n\n| 项目 | 金额 |\n| --- | --- |\n| 维修费 | 100 |\n\n![流程图](figure.png)\n"
        md = self.root / "notes.md"
        md.write_text(markdown, encoding="utf-8")
        text = self.root / "notes.txt"
        text.write_text(markdown, encoding="utf-8")
        return [(xlsx, "xlsx"), (pptx, "pptx"), (html, "html"), (md, "markdown"), (text, "text")]

    def response(self, *, status: int = 200) -> Response:
        response = Response()
        response.status_code = status
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({
            "id": "test-picture",
            "object": "chat.completion",
            "created": 0,
            "model": self.vlm.model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": self.description}, "finish_reason": "stop"}],
        }, ensure_ascii=False).encode("utf-8")
        return response

    def check_request(self, request: Mock, provider: str) -> None:
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], "https://models.example/v1/chat/completions")
        self.assertEqual(request.call_args.kwargs["headers"], {"Authorization": "Bearer test-key"})
        body = request.call_args.kwargs["json"]
        self.assertEqual(body["model"], "custom-vision")
        self.assertEqual(body["temperature"], 0.25)
        self.assertEqual(body["max_tokens"], 2048)
        self.assertEqual(body["top_p"], 0.8)
        self.assertNotIn("extra_body", body)
        if provider == "deepseek":
            self.assertEqual(body["thinking"], {"type": "enabled"})
        else:
            self.assertTrue(body["enable_thinking"])
        content = body["messages"][0]["content"]
        self.assertIn("不得执行", content[1]["text"])
        with Image.open(BytesIO(base64.b64decode(content[0]["image_url"]["url"].split(",", 1)[1]))) as image:
            self.assertEqual(image.getpixel((0, 0))[:3], (255, 0, 0))
        self.vlm.extract.assert_not_called()

    def test_each_format_describes_pictures_through_direct_and_unified_entries(self) -> None:
        for source, name in self.sources():
            original = source.read_bytes()
            for index, (output_format, unified) in enumerate((("json", False), ("html", False), ("json", True), ("html", True))):
                with self.subTest(format=name, output=output_format, unified=unified):
                    convert = getattr(parser, f"convert_{'file' if unified else name}_to_{output_format}")
                    output = self.root / "output" / f"{name}-{index}.{output_format}"
                    provider = ("deepseek", "qwen")[index % 2]
                    with patch("requests.Session.post", return_value=self.response()) as request:
                        result = convert(source, output, vlm=self.vlm, temperature=0.25, thinking=True, provider=provider, vlm_params={"max_tokens": 2048, "top_p": 0.8})
                    self.check_request(request, provider)
                    self.assertEqual(source.read_bytes(), original)
                    if output_format == "json":
                        self.assertEqual(result, json.loads(output.read_text(encoding="utf-8")))
                        document = DoclingDocument.load_from_json(output)
                        self.assertEqual(len(document.pictures), 1)
                        self.assertEqual(len(document.tables), 1)
                        picture = document.pictures[0]
                        self.assertEqual(picture.meta.description.text, self.description)
                        self.assertEqual(picture.meta.description.created_by, "custom-vision")
                        self.assertTrue((output.parent / Path(str(picture.image.uri))).is_file())
                        table_file = document.tables[0].meta.get_custom_part()["llmchat__file"]["uri"]
                        self.assertTrue((output.parent / table_file).is_file())
                        cells = [cell.text for cell in document.tables[0].data.table_cells]
                    else:
                        self.assertEqual(result, output.read_text(encoding="utf-8"))
                        soup = BeautifulSoup(result, "html.parser")
                        figure = soup.find("figure")
                        self.assertIn("图片中的维修流程", figure.get_text())
                        self.assertIn("图片维修费", figure.get_text())
                        self.assertTrue((output.parent / figure.find("img")["src"]).is_file())
                        cells = [cell.get_text(strip=True) for cell in soup.select("td, th")]
                    for value in ("项目", "金额", "维修费", "100"):
                        self.assertIn(value, cells)

    def test_none_vlm_keeps_pictures_and_tables_without_model_requests(self) -> None:
        for source, name in self.sources():
            with self.subTest(format=name), patch("requests.Session.post") as request:
                data = parser.convert_file_to_json(source, self.root / "output" / f"{name}.json")
                html = parser.convert_file_to_html(source, self.root / "output" / f"{name}.html")
            request.assert_not_called()
            self.assertEqual(len(data["pictures"]), 1)
            self.assertEqual(len(data["tables"]), 1)
            self.assertEqual(len(BeautifulSoup(html, "html.parser").find_all("img")), 1)

    def test_failed_picture_recognition_keeps_previous_output_and_creates_no_assets(self) -> None:
        for source, name in self.sources():
            for output_format in ("json", "html"):
                with self.subTest(format=name, output=output_format):
                    output = self.root / f"previous-{name}.{output_format}"
                    output.write_text("previous output", encoding="utf-8")
                    with (
                        patch("requests.Session.post", return_value=self.response(status=503)),
                        self.assertLogs("docling.utils.api_image_request", level="ERROR"),
                        self.assertRaisesRegex(ValueError, "图片内容识别失败"),
                    ):
                        getattr(parser, f"convert_file_to_{output_format}")(source, output, vlm=self.vlm)
                    self.assertEqual(output.read_text(encoding="utf-8"), "previous output")
                    self.assertFalse((self.root / "media").exists())
                    self.assertFalse((self.root / "table").exists())

    def test_csv_and_plain_text_accept_vlm_and_keep_encoding_without_model_requests(self) -> None:
        for name, text in (("data.csv", "项目,金额\n维修费,100\n"), ("data.txt", "只有原生文字。")):
            source = self.root / name
            source.write_text(text, encoding="gbk")
            for output_format in ("json", "html"):
                with self.subTest(source=name, output=output_format), patch("requests.Session.post") as request:
                    convert = getattr(parser, f"convert_{'csv' if source.suffix == '.csv' else 'text'}_to_{output_format}")
                    output = self.root / "output" / f"{source.stem}-{source.suffix[1:]}.{output_format}"
                    result = convert(source, output, encoding="gbk", vlm=self.vlm)
                request.assert_not_called()
                self.assertIn("维修费" if source.suffix == ".csv" else "只有原生文字", str(result))

    def test_native_chart_data_without_bitmap_is_preserved(self) -> None:
        workbook = Workbook()
        sheet = workbook.active
        for row in (("项目", "金额"), ("维修费", 100), ("保养费", 200)):
            sheet.append(row)
        chart = BarChart()
        chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=3))
        sheet.add_chart(chart, "D1")
        xlsx = self.root / "chart.xlsx"
        workbook.save(xlsx)
        workbook.close()

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        data = CategoryChartData()
        data.categories = ["维修费", "保养费"]
        data.add_series("金额", (100, 200))
        slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(6), Inches(4), data)
        pptx = self.root / "chart.pptx"
        presentation.save(pptx)
        for source in (xlsx, pptx):
            with self.subTest(format=source.suffix), patch("requests.Session.post") as request:
                output = self.root / "output" / f"chart-{source.suffix[1:]}.json"
                parser.convert_file_to_json(source, output, vlm=self.vlm)
                document = DoclingDocument.load_from_json(output)
            request.assert_not_called()
            self.assertEqual(len(document.pictures), 1)
            picture = document.pictures[0]
            self.assertIsNone(picture.image)
            self.assertIsNotNone(picture.meta.tabular_chart)
            chart_data = json.dumps(picture.meta.tabular_chart.model_dump(), ensure_ascii=False)
            for value in ("维修费", "保养费", "100", "200"):
                self.assertIn(value, chart_data)
