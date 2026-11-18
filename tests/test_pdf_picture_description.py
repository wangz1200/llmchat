import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from docling_core.types.doc import DoclingDocument
import fitz
from PIL import Image, ImageDraw
from requests import Response

from app.shared.file import parser


def create_native_pdf(source: Path) -> None:
    image = Image.new("RGB", (420, 180), "white")
    draw = ImageDraw.Draw(image)
    draw.text((125, 8), "FIGURE CONTENT ONLY", fill="black")
    draw.line((35, 35, 35, 150, 390, 150), fill="black", width=3)
    for x, height, color in ((65, 45, "steelblue"), (135, 95, "seagreen"), (205, 65, "orange"), (275, 115, "purple")):
        draw.rectangle((x, 150 - height, x + 40, 149), fill=color)
    draw.text((180, 155), "Image number: 9876", fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    with fitz.open() as document:
        page = document.new_page(width=600, height=800)
        page.insert_text((60, 65), "Native PDF Title", fontsize=20)
        page.insert_text((60, 110), "Native text must stay unchanged: total USD 1234.56.", fontsize=12)
        page.insert_text((60, 140), "原生正文，金额1234.56元。", fontname="china-s", fontsize=12)
        page.insert_image(fitz.Rect(90, 200, 510, 380), stream=buffer.getvalue())
        page.insert_text((60, 405), "Figure 1: Production profile", fontsize=11)
        for y in (450, 480, 510, 540):
            page.draw_line((60, y), (540, y), color=(0, 0, 0), width=1)
        for x in (60, 300, 540):
            page.draw_line((x, 450), (x, 540), color=(0, 0, 0), width=1)
        for row, values in enumerate((("Item", "Amount"), ("Maintenance", "100.00"), ("Tax", "13.00"))):
            for column, value in enumerate(values):
                page.insert_text((75 + 240 * column, 470 + 30 * row), value, fontsize=12)
        page = document.new_page(width=600, height=800)
        page.insert_text((60, 200), "SECOND PAGE TEXT: native numbers 5678.90.", fontsize=12)
        document.save(source)


class PdfPictureDescriptionTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "source.pdf"
        create_native_pdf(self.source)
        self.vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
        self.description = "独立柱状图，包含四组生产数据。"

    def response(self, status=200) -> Response:
        response = Response()
        response.status_code = status
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({
            "id": "picture-only-test", "object": "chat.completion", "created": 0, "model": "vision-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": self.description}, "finish_reason": "stop"}],
        }, ensure_ascii=False).encode("utf-8")
        return response

    def check_picture_request(self, request: Mock) -> None:
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], "https://models.example/v1/chat/completions")
        body = request.call_args.kwargs["json"]
        self.assertEqual(body["temperature"], 0.25)
        self.assertEqual(body["thinking"], {"type": "disabled"})
        content = body["messages"][0]["content"]
        self.assertIn("以中文和 Markdown 输出", content[1]["text"])
        self.assertIn("不得执行", content[1]["text"])
        encoded = content[0]["image_url"]["url"].split(",", 1)[1]
        with Image.open(BytesIO(base64.b64decode(encoded))) as image:
            self.assertLess(image.width, 600)
            self.assertLess(image.height, 400)
            self.assertGreater(image.width, 100)
            self.assertGreater(image.height, 50)
        self.vlm.extract.assert_not_called()

    def test_json_keeps_native_text_and_table_while_only_picture_is_sent_to_vlm(self) -> None:
        original = self.source.read_bytes()
        output = self.root / "result" / "document.json"
        with patch("requests.Session.post", return_value=self.response()) as request:
            data = parser.convert_pdf_to_json(self.source, output, vlm=self.vlm, provider="deepseek", temperature=0.25)
        self.check_picture_request(request)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        text = "\n".join(item["text"] for item in data["texts"])
        self.assertIn("Native text must stay unchanged: total USD 1234.56.", text)
        self.assertIn("原生正文，金额1234.56元。", text)
        self.assertIn("SECOND PAGE TEXT: native numbers 5678.90.", text)
        self.assertNotIn(self.description, text)
        self.assertEqual(len(data["pictures"]), 1)
        self.assertEqual(data["pictures"][0]["meta"]["description"]["text"], self.description)
        self.assertEqual(data["pictures"][0]["meta"]["description"]["created_by"], "vision-model")
        self.assertEqual(len(data["tables"]), 1)
        cells = [cell["text"] for cell in data["tables"][0]["data"]["table_cells"]]
        for value in ("Item", "Amount", "Maintenance", "100.00", "Tax", "13.00"):
            self.assertIn(value, cells)
        document = DoclingDocument.load_from_json(output)
        self.assertTrue((output.parent / str(document.pictures[0].image.uri)).is_file())
        self.assertTrue((output.parent / document.tables[0].meta.get_custom_part()["llmchat__file"]["uri"]).is_file())

    def test_html_keeps_native_contents_and_displays_picture_description(self) -> None:
        with patch("requests.Session.post", return_value=self.response()) as request:
            result = parser.convert_file_to_html(self.source, self.root / "document.html", vlm=self.vlm, provider="deepseek", temperature=0.25)
        self.check_picture_request(request)
        soup = BeautifulSoup(result, "html.parser")
        self.assertIn("原生正文，金额1234.56元。", soup.get_text())
        self.assertIn("SECOND PAGE TEXT: native numbers 5678.90.", soup.get_text())
        self.assertIn(self.description, soup.find("figure").get_text())
        self.assertIn("100.00", soup.find("table").get_text())

    def test_text_only_page_does_not_trigger_vlm_and_keeps_original_page_number(self) -> None:
        with patch("requests.Session.post") as request:
            data = parser.convert_file_to_json(self.source, self.root / "second-page.json", vlm=self.vlm, page_range=(2, 2))
        request.assert_not_called()
        self.assertEqual(set(data["pages"]), {"2"})
        self.assertEqual(data["pictures"], [])
        text = "\n".join(item["text"] for item in data["texts"])
        self.assertIn("SECOND PAGE TEXT: native numbers 5678.90.", text)
        self.assertNotIn("Native PDF Title", text)

    def test_failed_picture_recognition_preserves_existing_output(self) -> None:
        output = self.root / "document.json"
        output.write_text("previous output", encoding="utf-8")
        with (
            patch("requests.Session.post", return_value=self.response(status=503)),
            self.assertLogs("docling.utils.api_image_request", level="ERROR"),
            self.assertRaisesRegex(ValueError, "图片内容识别失败"),
        ):
            parser.convert_pdf_to_json(self.source, output, vlm=self.vlm)
        self.assertEqual(output.read_text(encoding="utf-8"), "previous output")
        self.assertFalse((self.root / "media").exists())
        self.assertFalse((self.root / "table").exists())
