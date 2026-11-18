import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from docling.datamodel.base_models import ConversionStatus
from docling_core.types.doc import DocItemLabel, DoclingDocument, PictureItem, TableItem, TextItem
from docx import Document
from PIL import Image
from requests import Response

from app.shared.file import parser


class WordParserClassTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "word.DOCX"
        document = Document()
        document.add_heading("维修资料", level=1)
        document.add_paragraph("图片前正文。")
        for index, color in enumerate(("red", "blue")):
            path = self.root / f"figure-{index}.png"
            Image.new("RGB", (48, 32), color).save(path)
            document.add_picture(str(path))
        document.add_paragraph("图片后正文。")
        table = document.add_table(rows=3, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "费用汇总"
        table.cell(1, 0).text = "项目"
        table.cell(1, 1).text = "金额"
        table.cell(2, 0).text = "维修费"
        table.cell(2, 1).text = "100元"
        document.save(self.source)

    def model_params(self, provider="deepseek") -> parser.LmParams:
        return parser.LmParams(
            model="vision-model",
            provider=provider,
            url="https://models.example/v1/",
            key="test-key",
            temperature=0.25,
            max_tokens=4096,
        )

    def response(self, text: str, status=200) -> Response:
        response = Response()
        response.status_code = status
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({
            "id": "word-class-test",
            "object": "chat.completion",
            "created": 0,
            "model": "vision-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        }, ensure_ascii=False).encode("utf-8")
        return response

    def test_native_word_keeps_order_merged_cells_and_local_assets(self) -> None:
        original = self.source.read_bytes()
        instance = parser.Word(self.source)
        instance.document = DoclingDocument(name="过时的内存结果")
        with (
            patch("requests.Session.post") as request,
            patch.object(parser.DocumentConverter, "convert", autospec=True, side_effect=parser.DocumentConverter.convert) as convert,
        ):
            data = instance.to_json()
            self.assertIsNotNone(instance.document)
            data = instance.to_json()
            self.assertEqual(convert.call_count, 1)
        request.assert_not_called()
        output = self.source.with_suffix(".json")
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        document = DoclingDocument.load_from_json(output)
        self.assertTrue(any(item.label == DocItemLabel.SECTION_HEADER and item.text == "维修资料" for item in document.texts))
        content = [
            item.text if isinstance(item, TextItem) else "图片" if isinstance(item, PictureItem) else "表格"
            for item, _ in document.iterate_items()
            if isinstance(item, (TextItem, PictureItem, TableItem))
        ]
        self.assertEqual(content, ["维修资料", "图片前正文。", "图片", "图片", "图片后正文。", "表格"])
        self.assertEqual(len(document.pictures), 2)
        for picture in document.pictures:
            path = Path(str(picture.image.uri))
            self.assertEqual(path.parent, Path("media"))
            self.assertRegex(path.name, r"^\d{6}\.png$")
            self.assertTrue((self.root / path).is_file())
        self.assertEqual(len(document.tables), 1)
        table = document.tables[0]
        self.assertEqual([[cell.text for cell in row] for row in table.data.grid], [
            ["费用汇总", "费用汇总"], ["项目", "金额"], ["维修费", "100元"],
        ])
        self.assertEqual(next(cell for cell in table.data.table_cells if cell.text == "费用汇总").col_span, 2)
        asset = table.meta.get_custom_part()["llmchat__file"]
        self.assertEqual(asset, {"uri": "table/000001.html", "mimetype": "text/html"})
        self.assertIn('colspan="2"', (self.root / asset["uri"]).read_text(encoding="utf-8"))

    def test_vlm_describes_each_picture_with_provider_params(self) -> None:
        descriptions = ["图片一：维修流程。", "图片二：金额100元。"]
        names = ["维修流程图", "费用金额图"]
        for provider in ("deepseek", "qwen"):
            with self.subTest(provider=provider):
                params = self.model_params(provider)
                responses = [self.response(text) for text in descriptions] + [
                    self.response(json.dumps({"action": "generate", "caption_ref": None, "name": name}))
                    for name in names
                ]
                with patch("requests.Session.post", side_effect=responses) as request:
                    instance = parser.Word(self.source, vlm_params=params)
                    data = instance.to_json(rebuild=True)
                self.assertEqual(request.call_count, 4)
                for call in request.call_args_list:
                    self.assertEqual(call.args[0], "https://models.example/v1/chat/completions")
                    self.assertEqual(call.kwargs["headers"], {"Authorization": "Bearer test-key"})
                    payload = call.kwargs["json"]
                    for name, value in params.to_params()["params"].items():
                        self.assertEqual(payload[name], value)
                    self.assertNotIn("url", payload)
                    self.assertNotIn("headers", payload)
                    self.assertEqual(payload["messages"][-1]["content"][0]["type"], "image_url")
                self.assertEqual([item.meta.description.text for item in instance.document.pictures], descriptions)
                self.assertTrue(all(item.meta.description.created_by == params.model for item in instance.document.pictures))
                self.assertEqual([item.caption_text(instance.document) for item in instance.document.pictures], names)
                self.assertIn("图片前正文。", [item["text"] for item in data["texts"]])
                self.assertEqual(data["tables"][0]["data"]["num_cols"], 2)

    def test_failed_picture_recognition_after_rebuild_leaves_no_json(self) -> None:
        output = self.source.with_suffix(".json")
        output.write_text("previous", encoding="utf-8")
        with (
            patch("requests.Session.post", side_effect=[self.response("unavailable", 503), self.response("图片二")]),
            self.assertLogs("docling.utils.api_image_request", level="ERROR"),
            self.assertRaisesRegex(ValueError, "图片内容识别失败"),
        ):
            parser.Word(self.source, vlm_params=self.model_params()).to_json(rebuild=True)
        self.assertFalse(output.exists())
        self.assertFalse((self.root / "media").exists())
        self.assertFalse((self.root / "table").exists())

    def test_text_only_word_needs_no_vlm_requests(self) -> None:
        source = self.root / "text.docx"
        document = Document()
        document.add_paragraph("只有原生文字。")
        document.save(source)
        with patch("requests.Session.post") as request:
            data = parser.Word(source, vlm_params=self.model_params()).to_json()
        request.assert_not_called()
        self.assertEqual(data["pictures"], [])
        self.assertEqual(data["tables"], [])
        self.assertEqual(data["texts"][0]["text"], "只有原生文字。")

    def test_partial_conversion_after_rebuild_leaves_no_json(self) -> None:
        output = self.source.with_suffix(".json")
        output.write_text("previous", encoding="utf-8")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.PARTIAL_SUCCESS, errors=["incomplete"])
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "DOCX 解析不完整"):
                parser.Word(self.source).to_json(rebuild=True)
        self.assertFalse(output.exists())

    def test_missing_json_regenerates_instead_of_reusing_memory(self) -> None:
        instance = parser.Word(self.source)
        output = self.source.with_suffix(".json")
        with (
            patch("requests.Session.post") as request,
            patch.object(parser.DocumentConverter, "convert", autospec=True, side_effect=parser.DocumentConverter.convert) as convert,
        ):
            instance.to_json()
            output.unlink()
            source = Document(self.source)
            source.add_paragraph("JSON 丢失后重新解析的内容。")
            source.save(self.source)
            data = instance.to_json()
            self.assertEqual(convert.call_count, 2)
        request.assert_not_called()
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertIn("JSON 丢失后重新解析的内容。", [item["text"] for item in data["texts"]])
        self.assertTrue((instance.media_dir / "000003.png").is_file())
        self.assertTrue((instance.table_dir / "000002.html").is_file())

    def test_existing_json_is_read_without_conversion_or_writes(self) -> None:
        cached = {"cached": True, "content": "已有的解析结果"}
        self.source.with_suffix(".json").write_text(json.dumps(cached), encoding="utf-8")
        media = self.root / "media"
        media.mkdir()
        Image.new("RGBA", (3, 2), (12, 34, 56, 78)).save(media / "000003.png")
        table = self.root / "table"
        table.mkdir()
        (table / "000007.html").write_text("previous table", encoding="utf-8")
        before = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        instance = parser.Word(self.source, vlm_params=self.model_params())
        instance.document = DoclingDocument(name="与磁盘不同的内存结果")
        with patch.object(parser, "DocumentConverter") as converter, patch("requests.Session.post") as request:
            data = instance.to_json()
        converter.assert_not_called()
        request.assert_not_called()
        after = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(after, before)
        self.assertEqual(data, cached)

    def test_rebuild_clears_all_assets_and_recognizes_source_changes(self) -> None:
        instance = parser.Word(self.source)
        output = self.source.with_suffix(".json")
        other_json = self.root / "other.json"
        other_json.write_text("other document", encoding="utf-8")
        with patch.object(parser.DocumentConverter, "convert", autospec=True, side_effect=parser.DocumentConverter.convert) as convert:
            instance.to_json()
            for directory in (instance.media_dir, instance.table_dir):
                (directory / "old" / "nested").mkdir(parents=True)
                (directory / "old" / "nested" / "obsolete.txt").write_text("obsolete", encoding="utf-8")
                (directory / "999999.tmp").write_bytes(b"obsolete")
            source = Document(self.source)
            source.add_paragraph("强制重建后识别的新内容。")
            source.save(self.source)
            original = self.source.read_bytes()
            data = instance.to_json(rebuild=True)
            self.assertEqual(convert.call_count, 2)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(other_json.read_text(encoding="utf-8"), "other document")
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertIn("强制重建后识别的新内容。", [item["text"] for item in data["texts"]])
        self.assertEqual(sorted(path.name for path in instance.media_dir.iterdir()), ["000001.png", "000002.png"])
        self.assertEqual([path.name for path in instance.table_dir.iterdir()], ["000001.html"])

    def test_clear_removes_outputs_clears_memory_and_is_repeatable(self) -> None:
        instance = parser.Word(self.source)
        instance.document = DoclingDocument(name="旧解析结果")
        original = self.source.read_bytes()
        output = self.source.with_suffix(".json")
        output.write_text("previous", encoding="utf-8")
        other = self.root / "other.json"
        other.write_text("other", encoding="utf-8")
        for directory in (instance.media_dir, instance.table_dir):
            (directory / "nested").mkdir(parents=True)
            (directory / "nested" / "old.bin").write_bytes(b"old")
        instance._clear()
        self.assertFalse(output.exists())
        self.assertFalse(instance.media_dir.exists())
        self.assertFalse(instance.table_dir.exists())
        self.assertIsNone(instance.document)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(other.read_text(encoding="utf-8"), "other")
        instance._clear()

    def test_rebuild_rejects_cleanup_outside_source_directories(self) -> None:
        outside = Path(self.enterContext(TemporaryDirectory())).resolve()
        protected = outside / "keep.txt"
        protected.write_text("keep", encoding="utf-8")
        output = self.source.with_suffix(".json")
        output.write_text("previous", encoding="utf-8")
        instance = parser.Word(self.source)
        instance.media_dir = outside
        with patch.object(parser, "DocumentConverter") as converter:
            with self.assertRaisesRegex(ValueError, "解析输出目录"):
                instance.to_json(rebuild=True)
        converter.assert_not_called()
        self.assertEqual(protected.read_text(encoding="utf-8"), "keep")
        self.assertEqual(output.read_text(encoding="utf-8"), "previous")

    def test_rebuild_never_deletes_source_json(self) -> None:
        source = self.root / "source.json"
        source.write_text('{"source":true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "解析结果不能覆盖源文件"):
            parser.Word(source).to_json(rebuild=True)
        self.assertEqual(source.read_text(encoding="utf-8"), '{"source":true}')
