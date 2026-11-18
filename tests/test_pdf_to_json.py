import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from docling.datamodel.base_models import ConversionStatus
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
from docling_core.types.doc import DescriptionMetaField, DocItemLabel, DoclingDocument, ImageRef, PictureMeta, Size
from PIL import Image

from app.shared.file import parser


class PdfToJsonTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "source.pdf"
        self.source.write_bytes(b"PDF input for the mocked converter")
        self.vlm = Mock(url="https://models.example/v1/", key="test-key", model="vision-model", max_tokens=4096)

    def document(self, *, describe=False) -> DoclingDocument:
        document = DoclingDocument(name="解析样例")
        heading = document.add_heading("项目概况", level=1)
        document.add_text(label=DocItemLabel.TEXT, text="原始正文 <标签>，保留中文。", parent=heading)
        image = ImageRef.from_pil(Image.new("RGB", (24, 16), "red"), dpi=72)
        picture = document.add_picture(image=image, parent=heading)
        if describe:
            picture.meta = PictureMeta(description=DescriptionMetaField(text="独立图片识别结果", created_by="vision-model"))
        document.add_page(page_no=1, size=Size(width=24, height=16), image=image)
        return document

    def test_default_output_preserves_structure_and_references_images(self) -> None:
        document = self.document()
        original = self.source.read_bytes()
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        with patch.object(parser, "DocumentConverter", return_value=converter):
            data = parser.convert_pdf_to_json(self.source)

        output = self.source.with_suffix(".json")
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertEqual(data["schema_name"], "DoclingDocument")
        self.assertEqual(data["texts"][1]["text"], "原始正文 <标签>，保留中文。")
        self.assertEqual(data["texts"][1]["parent"]["$ref"], data["texts"][0]["self_ref"])
        self.assertEqual(self.source.read_bytes(), original)
        for image in (data["pictures"][0]["image"], data["pages"]["1"]["image"]):
            self.assertFalse(image["uri"].startswith("data:"))
            path = Path(image["uri"])
            self.assertFalse(path.is_absolute())
            self.assertTrue((output.parent / path).is_file())
        self.assertEqual(Path(data["pictures"][0]["image"]["uri"]).name, "000001.png")
        self.assertEqual(Path(data["pages"]["1"]["image"]["uri"]).name, "000002.png")
        DoclingDocument.load_from_json(output)

    def test_custom_output_creates_parent_directory(self) -> None:
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=self.document())
        output = self.root / "nested" / "result.json"
        with patch.object(parser, "DocumentConverter", return_value=converter):
            data = parser.convert_pdf_to_json(str(self.source), save_path=str(output), vlm=None)
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertTrue((self.source.parent / "media").is_dir())
        for item in (data["pictures"][0], data["pages"]["1"]):
            self.assertEqual((output.parent / item["image"]["uri"]).resolve().parent, self.source.parent / "media")

    def test_partial_conversion_does_not_replace_existing_output(self) -> None:
        output = self.root / "result.json"
        output.write_text('{"previous":true}', encoding="utf-8")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.PARTIAL_SUCCESS, errors=["incomplete"])
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "解析不完整"):
                parser.convert_pdf_to_json(self.source, save_path=output, vlm=self.vlm)
        self.assertEqual(output.read_text(encoding="utf-8"), '{"previous":true}')

    def test_invalid_paths_fail_before_conversion(self) -> None:
        word = self.root / "input.docx"
        word.write_bytes(b"not a PDF")
        with patch.object(parser, "DocumentConverter") as converter:
            with self.assertRaises(FileNotFoundError):
                parser.convert_pdf_to_json(self.root / "missing.pdf", vlm=self.vlm)
            with self.assertRaises(ValueError):
                parser.convert_pdf_to_json(word, vlm=self.vlm)
            for output in (self.source, self.root / "result.txt"):
                with self.assertRaises(ValueError):
                    parser.convert_pdf_to_json(self.source, save_path=output, vlm=self.vlm)
            converter.assert_not_called()

    def test_none_vlm_uses_standard_pipeline_without_remote_vlm(self) -> None:
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=self.document())
        with (
            patch.object(parser, "DocumentConverter", return_value=converter) as factory,
            patch.object(parser, "ApiVlmEngineOptions") as api,
            patch.object(parser, "VlmPipelineOptions") as vlm_options,
        ):
            parser.convert_pdf_to_json(self.source, vlm=None, page_range=(2, 3))
        option = factory.call_args.kwargs["format_options"][parser.InputFormat.PDF]
        self.assertIs(option.pipeline_cls, parser._PdfPipeline)
        self.assertTrue(issubclass(option.pipeline_cls, StandardPdfPipeline))
        self.assertFalse(option.pipeline_options.enable_remote_services)
        self.assertTrue(option.pipeline_options.generate_page_images)
        self.assertTrue(option.pipeline_options.generate_picture_images)
        self.assertFalse(option.pipeline_options.do_ocr)
        converter.convert.assert_called_once_with(self.source.resolve(), page_range=(2, 3))
        api.assert_not_called()
        vlm_options.assert_not_called()

    def test_vlm_only_describes_pictures_and_page_range_is_forwarded(self) -> None:
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=self.document(describe=True))
        with patch.object(parser, "DocumentConverter", return_value=converter) as factory:
            parser.convert_pdf_to_json(self.source, vlm=self.vlm, page_range=(2, 3))
        option = factory.call_args.kwargs["format_options"][parser.InputFormat.PDF]
        self.assertIs(option.pipeline_cls, parser._PdfPipeline)
        pipeline = option.pipeline_options
        self.assertTrue(pipeline.enable_remote_services)
        self.assertTrue(pipeline.generate_page_images)
        self.assertTrue(pipeline.generate_picture_images)
        self.assertFalse(pipeline.do_ocr)
        self.assertTrue(pipeline.do_picture_description)
        api = pipeline.picture_description_options
        self.assertEqual(str(api.url), "https://models.example/v1/chat/completions")
        self.assertEqual(api.headers, {"Authorization": "Bearer test-key"})
        self.assertEqual(api.params["model"], "vision-model")
        converter.convert.assert_called_once_with(self.source.resolve(), page_range=(2, 3))
        self.vlm.extract.assert_not_called()

    def test_model_failure_propagates_without_replacing_output(self) -> None:
        output = self.root / "result.json"
        output.write_text('{"previous":true}', encoding="utf-8")
        converter = Mock()
        converter.convert.side_effect = RuntimeError("VLM request failed")
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(RuntimeError, "VLM request failed"):
                parser.convert_pdf_to_json(self.source, save_path=output, vlm=self.vlm)
        self.assertEqual(output.read_text(encoding="utf-8"), '{"previous":true}')
