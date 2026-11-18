import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from docling_core.types.doc import (
    DocItemLabel,
    DoclingDocument,
    Formatting,
    ImageRef,
    TableCell,
    TableData,
)
from docx import Document
from PIL import Image
from requests import Response

from app.shared.file.parser import LmParams, Parser, Word


class CaptionReviewTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "document.docx"
        self.llm = LmParams(
            provider="deepseek", model="text-review", url="https://text.example/v1",
            key="test-key", thinking=False, temperature=0,
        )
        self.vlm = LmParams(
            provider="qwen", model="vision-review", url="https://vision.example/v1",
            thinking=False, temperature=0,
        )

    def response(self, result) -> Response:
        response = Response()
        response.status_code = 200
        response.headers["content-type"] = "application/json"
        content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        response._content = json.dumps({
            "id": "caption-review-test",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [{
                "index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }],
        }).encode("utf-8")
        return response

    def table(self, document, parent):
        return document.add_table(parent=parent, data=TableData(
            num_rows=2, num_cols=2,
            table_cells=[
                TableCell(text=value, column_header=row == 0,
                          start_row_offset_idx=row, end_row_offset_idx=row + 1,
                          start_col_offset_idx=column, end_col_offset_idx=column + 1)
                for row, values in enumerate([["年度", "产量（吨）"], ["2022", "100"]])
                for column, value in enumerate(values)
            ],
        ))

    def document(self):
        document = DoclingDocument(name="油田资料")
        heading = document.add_heading("项目概况", level=1)
        section = document.add_heading("开发现状", level=2, parent=heading)
        picture = document.add_picture(
            parent=section,
            image=ImageRef.from_pil(Image.new("RGB", (20, 10), "red"), dpi=72),
        )
        wrong = document.add_text(label=DocItemLabel.CAPTION, text="图9 错误关联", parent=section)
        picture.captions.append(wrong.get_ref())
        correct = document.add_text(label=DocItemLabel.TEXT, text="图1 生产曲线", parent=section)
        table = self.table(document, section)
        inline = document.add_inline_group(parent=section)
        first = document.add_text(
            label=DocItemLabel.TEXT, text="表1 ", parent=inline,
            formatting=Formatting(bold=True),
        )
        last = document.add_text(label=DocItemLabel.TEXT, text="年度产量表", parent=inline)
        instance = Parser(self.source, llm_params=self.llm, vlm_params=self.vlm)
        instance.document = document
        return instance, picture, table, wrong, correct, inline, first, last

    def test_rebinds_original_captions_including_a_formatted_title(self) -> None:
        instance, picture, table, wrong, correct, inline, first, last = self.document()
        with patch("requests.Session.post", side_effect=[
            self.response({"action": "bind", "caption_ref": correct.self_ref, "name": None}),
            self.response({"action": "bind", "caption_ref": inline.self_ref, "name": None}),
        ]) as request:
            instance._review_captions()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(picture.captions, [correct.get_ref()])
        self.assertEqual(table.captions, [first.get_ref(), last.get_ref()])
        self.assertEqual(wrong.text, "图9 错误关联")
        self.assertEqual(picture.caption_text(instance.document), "图1 生产曲线")
        self.assertEqual(table.caption_text(instance.document), "表1 年度产量表")
        image_request, table_request = request.call_args_list
        self.assertEqual(image_request.args[0], "https://vision.example/v1/chat/completions")
        image_payload = image_request.kwargs["json"]
        self.assertFalse(image_payload["enable_thinking"])
        user_content = image_payload["messages"][1]["content"]
        self.assertTrue(user_content[0]["image_url"]["url"].startswith("data:image/png;base64,"))
        context = json.loads(user_content[1]["text"])
        self.assertEqual(context["headings"], ["项目概况", "开发现状"])
        self.assertIn(correct.self_ref, [candidate["ref"] for candidate in context["candidates"]])
        self.assertEqual(table_request.args[0], "https://text.example/v1/chat/completions")
        self.assertEqual(table_request.kwargs["json"]["thinking"], {"type": "disabled"})
        table_context = json.loads(table_request.kwargs["json"]["messages"][1]["content"])
        self.assertIn("产量（吨）", table_context["table"])
        self.assertIn("100", table_context["table"])
        restored = DoclingDocument.model_validate(instance.document.export_to_dict())
        self.assertEqual(restored.pictures[0].caption_text(restored), "图1 生产曲线")
        self.assertEqual(restored.tables[0].caption_text(restored), "表1 年度产量表")

    def test_generated_names_have_provenance_and_unresolved_has_no_name(self) -> None:
        instance, picture, table, _, _, _, _, _ = self.document()
        with patch("requests.Session.post", side_effect=[
            self.response({"action": "generate", "caption_ref": None, "name": "油田生产曲线"}),
            self.response({"action": "unresolved", "caption_ref": None, "name": None}),
        ]):
            instance._review_captions()
        self.assertEqual(picture.caption_text(instance.document), "油田生产曲线")
        caption = picture.captions[0].resolve(instance.document)
        self.assertEqual(caption.parent, picture.get_ref())
        self.assertEqual(caption.meta.get_custom_part()["llmchat__caption_review"], {
            "action": "generate", "created_by": "vision-review",
        })
        self.assertEqual(table.captions, [])
        self.assertEqual(table.meta.get_custom_part()["llmchat__caption_review"]["action"], "unresolved")

    def test_invalid_model_results_fail_without_guessing(self) -> None:
        results = [
            {"action": "bind", "caption_ref": "#/texts/9999", "name": None},
            {"action": "generate", "caption_ref": None, "name": "  "},
            {"action": "unresolved", "caption_ref": None, "name": "猜测标题"},
            '```json\n{"action":"unresolved","caption_ref":null,"name":null}\n```',
        ]
        for result in results:
            with self.subTest(result=result):
                instance, picture, _, _, _, _, _, _ = self.document()
                previous = list(picture.captions)
                with patch("requests.Session.post", return_value=self.response(result)):
                    with self.assertRaises(ValueError):
                        instance._review_captions()
                self.assertEqual(picture.captions, previous)

    def test_unconfigured_models_make_no_requests(self) -> None:
        instance, _, table, _, _, _, _, _ = self.document()
        instance.vlm_params = None
        with patch("requests.Session.post", return_value=self.response({
            "action": "generate", "caption_ref": None, "name": "年度产量表",
        })) as request:
            instance._review_captions()
        self.assertEqual(request.call_count, 1)
        self.assertEqual(table.caption_text(instance.document), "年度产量表")
        instance.llm_params = None
        with patch("requests.Session.post") as request:
            instance._review_captions()
        request.assert_not_called()

    def test_word_to_json_saves_reviewed_names_and_exports_them_once(self) -> None:
        image = self.root / "figure.png"
        Image.new("RGB", (20, 10), "red").save(image)
        source = Document()
        source.add_heading("项目概况", level=1)
        source.add_picture(str(image))
        source.add_paragraph("图1 生产曲线")
        table = source.add_table(rows=2, cols=2)
        for row, values in zip(table.rows, [["年度", "产量（吨）"], ["2022", "100"]]):
            for cell, value in zip(row.cells, values):
                cell.text = value
        source.add_paragraph("表1 年度产量表")
        source.save(self.source)

        def respond(url, **kwargs):
            messages = kwargs["json"]["messages"]
            if len(messages) == 1:
                return self.response("图片识别：生产曲线。")
            content = messages[1]["content"]
            context = json.loads(content[-1]["text"] if isinstance(content, list) else content)
            title = "图1 生产曲线" if context["type"] == "picture" else "表1 年度产量表"
            candidate = next(item for item in context["candidates"] if item["text"] == title)
            return self.response({"action": "bind", "caption_ref": candidate["ref"], "name": None})

        instance = Word(self.source, llm_params=self.llm, vlm_params=self.vlm)
        with patch("requests.Session.post", side_effect=respond) as request:
            data = instance.to_json()
            cached = instance.to_json()
        self.assertEqual(request.call_count, 3)
        self.assertEqual(cached, data)
        restored = DoclingDocument.load_from_json(self.source.with_suffix(".json"))
        self.assertEqual(restored.pictures[0].caption_text(restored), "图1 生产曲线")
        self.assertEqual(restored.tables[0].caption_text(restored), "表1 年度产量表")
        table_html = (self.root / "table/000001.html").read_text(encoding="utf-8")
        self.assertIn("表1 年度产量表", table_html)
        self.assertNotIn("caption_review", table_html)
        chunks = "\n".join(instance.to_chunk(chunk_size=10000))
        self.assertEqual(chunks.count("图1 生产曲线"), 1)
        self.assertEqual(chunks.count("表1 年度产量表"), 1)
        self.assertNotIn("caption_review", chunks)

    def test_failed_review_leaves_no_json_or_exported_assets(self) -> None:
        source = Document()
        source.add_heading("年度产量", level=1)
        source.add_table(rows=1, cols=2).cell(0, 0).text = "产量"
        source.save(self.source)
        original = self.source.read_bytes()
        instance = Word(self.source, llm_params=self.llm)
        with patch("requests.Session.post", return_value=self.response({
            "action": "bind", "caption_ref": "#/texts/9999", "name": None,
        })):
            with self.assertRaisesRegex(ValueError, "无效的原文引用"):
                instance.to_json()
        self.assertFalse(self.source.with_suffix(".json").exists())
        self.assertFalse((self.root / "media").exists())
        self.assertFalse((self.root / "table").exists())
        self.assertEqual(self.source.read_bytes(), original)

