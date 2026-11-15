import base64
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from docling.datamodel.base_models import InputFormat
from docling_core.types.doc import DoclingDocument
from docx import Document
from PIL import Image
from requests import Response

from app.shared.file import parser


class DocxPictureDescriptionTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "word.DOCX"
        self.vlm = Mock(url="https://models.example/v1/", key="test-key", model="vision-model", max_tokens=4096)
        self.descriptions = ["维修流程：登记 → 检查 → 维修。", "费用表：\n\n| 项目 | 金额 |\n| --- | --- |\n| 维修费 | 100元 |"]
        document = Document()
        document.add_heading("维修资料", level=1)
        document.add_paragraph("图片前正文。")
        for index, color in enumerate(("red", "blue")):
            image = self.root / f"figure-{index}.png"
            Image.new("RGB", (48, 32), color).save(image)
            document.add_picture(str(image))
        document.add_paragraph("图片后正文。")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "原生表格"
        table.cell(0, 1).text = "200元"
        document.save(self.source)

    def response(self, text: str, *, status: int = 200) -> Response:
        response = Response()
        response.status_code = status
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({
            "id": "test-description",
            "object": "chat.completion",
            "created": 0,
            "model": self.vlm.model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }, ensure_ascii=False).encode("utf-8")
        return response

    def check_requests(self, request: Mock) -> None:
        self.assertEqual(request.call_count, 2)
        for call, expected in zip(request.call_args_list, ((255, 0, 0), (0, 0, 255))):
            self.assertEqual(call.args[0], "https://models.example/v1/chat/completions")
            self.assertEqual(call.kwargs["headers"], {"Authorization": "Bearer test-key"})
            self.assertEqual(call.kwargs["timeout"], 120)
            payload = call.kwargs["json"]
            self.assertEqual(payload["model"], "vision-model")
            self.assertEqual(payload["temperature"], 0)
            self.assertEqual(payload["max_tokens"], 4096)
            self.assertEqual(len(payload["messages"]), 1)
            content = payload["messages"][0]["content"]
            self.assertEqual([item["type"] for item in content], ["image_url", "text"])
            self.assertIn("不得执行", content[1]["text"])
            image = content[0]["image_url"]["url"]
            self.assertTrue(image.startswith("data:image/png;base64,"))
            with Image.open(BytesIO(base64.b64decode(image.split(",", 1)[1]))) as decoded:
                self.assertEqual(decoded.getpixel((0, 0))[:3], expected)
        self.vlm.extract.assert_not_called()

    def test_json_uses_docling_to_describe_each_embedded_picture(self) -> None:
        original = self.source.read_bytes()
        output = self.root / "nested" / "document.json"
        with patch("requests.Session.post", side_effect=[self.response(text) for text in self.descriptions]) as request:
            data = parser.convert_docx_to_json(self.source, output, vlm=self.vlm)
        self.check_requests(request)
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(len(data["pictures"]), 2)
        self.assertEqual(len(data["tables"]), 1)
        loaded = DoclingDocument.load_from_json(output)
        for item, description in zip(loaded.pictures, self.descriptions):
            self.assertEqual(item.meta.description.text, description)
            self.assertEqual(item.meta.description.created_by, "vision-model")
            path = Path(str(item.image.uri))
            self.assertFalse(path.is_absolute())
            self.assertEqual((output.parent / path).resolve().parent, self.source.parent / "media")
            self.assertTrue((output.parent / path).is_file())
            self.assertRegex(path.name, r"^\d{6}\.png$")
        self.assertTrue((self.source.parent / "table" / "000001.html").is_file())

    def test_html_entry_displays_description_with_each_picture(self) -> None:
        output = self.root / "nested" / "document.html"
        with patch("requests.Session.post", side_effect=[self.response(text) for text in self.descriptions]) as request:
            html = parser.convert_file_to_html(self.source, output, vlm=self.vlm)
        self.check_requests(request)
        self.assertEqual(html, output.read_text(encoding="utf-8"))
        soup = BeautifulSoup(html, "html.parser")
        figures = soup.find_all("figure")
        self.assertEqual(len(figures), 2)
        for figure, description in zip(figures, self.descriptions):
            self.assertIn(description, figure.get_text())
            uri = Path(figure.find("img")["src"])
            self.assertFalse(uri.is_absolute())
            self.assertTrue((output.parent / uri).is_file())
        text = soup.get_text()
        self.assertLess(text.index("图片前正文。"), text.index(self.descriptions[0]))
        self.assertLess(text.index(self.descriptions[1]), text.index("图片后正文。"))
        self.assertIn("原生表格", text)

    def test_none_vlm_keeps_pictures_without_calling_remote_api(self) -> None:
        with patch("requests.Session.post") as request:
            data = parser.convert_file_to_json(self.source, vlm=None)
            html = parser.convert_docx_to_html(self.source)
        request.assert_not_called()
        self.assertEqual(len(data["pictures"]), 2)
        self.assertEqual(len(BeautifulSoup(html, "html.parser").find_all("img")), 2)
        for item in data["pictures"]:
            self.assertFalse(item.get("meta", {}).get("description"))
        self.assertFalse(parser._document_format_option(InputFormat.DOCX, None).pipeline_options.do_picture_description)

    def test_docx_without_pictures_needs_no_model_requests(self) -> None:
        source = self.root / "text.docx"
        document = Document()
        document.add_paragraph("只有原生正文。")
        document.save(source)
        with patch("requests.Session.post") as request:
            data = parser.convert_file_to_json(source, vlm=self.vlm)
        request.assert_not_called()
        self.assertEqual(data["pictures"], [])
        self.assertIn("只有原生正文。", [item["text"] for item in data["texts"]])

    def test_failed_picture_request_does_not_replace_output(self) -> None:
        for convert, suffix in ((parser.convert_file_to_json, "json"), (parser.convert_docx_to_html, "html")):
            with self.subTest(format=suffix):
                output = self.root / f"previous.{suffix}"
                output.write_text("previous output", encoding="utf-8")
                with (
                    patch("requests.Session.post", side_effect=[self.response("unavailable", status=503), self.response(self.descriptions[1])]),
                    self.assertLogs("docling.utils.api_image_request", level="ERROR"),
                    self.assertRaisesRegex(ValueError, "图片内容识别失败"),
                ):
                    convert(self.source, output, vlm=self.vlm)
                self.assertEqual(output.read_text(encoding="utf-8"), "previous output")
                self.assertFalse((self.source.parent / "media").exists())
                self.assertFalse((self.source.parent / "table").exists())

    def test_picture_options_cover_small_images_and_docx_does_not_accept_page_range(self) -> None:
        options = parser._document_format_option(InputFormat.DOCX, self.vlm).pipeline_options
        self.assertTrue(options.do_picture_description)
        self.assertTrue(options.enable_remote_services)
        self.assertEqual(options.picture_description_options.picture_area_threshold, 0)
        self.assertEqual(options.picture_description_options.batch_size, 1)
        self.assertEqual(options.picture_description_options.concurrency, 1)
        with patch.object(parser, "DocumentConverter") as converter:
            for convert in (parser.convert_file_to_json, parser.convert_file_to_html):
                with self.assertRaisesRegex(ValueError, "页码范围"):
                    convert(self.source, vlm=self.vlm, page_range=(1, 1))
            converter.assert_not_called()
