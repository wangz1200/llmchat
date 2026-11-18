import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from docling.datamodel.base_models import ConversionStatus
from docling_core.types.doc import (
    DescriptionMetaField,
    DocItemLabel,
    DoclingDocument,
    ImageRef,
    PictureMeta,
)
from PIL import Image

from app.shared.file import parser
from tests.test_pdf_picture_description import create_native_pdf


class PdfParserClassTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "source.pdf"
        create_native_pdf(self.source)

    def test_model_params_build_request_with_provider_fields(self) -> None:
        params = parser.LmParams(
            model="vision-model",
            provider="deepseek",
            url="https://models.example/v1",
            key="secret",
            temperature=0.25,
            max_tokens=4096,
        )
        self.assertEqual(params.to_params(), {
            "url": "https://models.example/v1/chat/completions",
            "headers": {"Authorization": "Bearer secret"},
            "params": {
                "model": "vision-model",
                "temperature": 0.25,
                "max_tokens": 4096,
                "thinking": {"type": "disabled"},
            },
        })
        params.thinking = True
        self.assertEqual(params.to_deepseek()["params"]["thinking"], {"type": "enabled"})
        params.provider = "qwen"
        self.assertEqual(params.to_params()["params"]["enable_thinking"], True)
        self.assertNotIn("thinking", params.to_qwen()["params"])
        params.provider = "openai"
        with self.assertRaisesRegex(ValueError, "思考参数"):
            params.to_openai()
        with self.assertRaisesRegex(ValueError, "思考参数"):
            params.to_params()
        params.thinking = False
        self.assertEqual(set(params.to_params()["params"]), {"model", "temperature", "max_tokens"})
        self.assertEqual(params.to_params(), params.to_openai())
        self.assertNotIn("secret", repr(params))
        for url in (
            "https://models.example/v1",
            "https://models.example/v1/",
            "https://models.example/v1/chat/completions",
            "https://models.example/v1/chat/completions/",
        ):
            params.url = url
            self.assertEqual(params._url(url=url), "https://models.example/v1/chat/completions")
            for convert in (params.to_deepseek, params.to_qwen, params.to_openai, params.to_params):
                request = convert()
                self.assertEqual(request["url"], "https://models.example/v1/chat/completions")
                self.assertNotIn("url", request["params"])
                self.assertNotIn("key", request["params"])
                self.assertEqual(params.url, url)
        params.key = ""
        self.assertEqual(params.to_params()["headers"], {})

    def test_native_pdf_round_trip_preserves_tables_and_reuses_conversion(self) -> None:
        instance = parser.PDF(self.source)
        output = self.source.with_suffix(".json")
        self.assertEqual(instance.root_dir, self.root)
        self.assertEqual(instance.media_dir, self.root / "media")
        self.assertEqual(instance.table_dir, self.root / "table")
        original = self.source.read_bytes()
        with patch.object(parser.DocumentConverter, "convert", autospec=True, side_effect=parser.DocumentConverter.convert) as convert:
            data = instance.to_json()
            self.assertIs(instance._text(), instance.document)
            self.assertEqual(convert.call_count, 1)
            self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
            data = instance.to_json()
            self.assertEqual(convert.call_count, 1)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(data, json.loads(output.read_text(encoding="utf-8")))
        self.assertEqual(data["schema_name"], "DoclingDocument")
        document = DoclingDocument.load_from_json(output)
        self.assertTrue(any("Native PDF Title" in item.text for item in document.texts))
        self.assertEqual([[cell.text for cell in row] for row in document.tables[0].data.grid], [
            ["Item", "Amount"], ["Maintenance", "100.00"], ["Tax", "13.00"],
        ])
        table_asset = document.tables[0].meta.get_custom_part()["llmchat__file"]
        self.assertEqual((output.parent / table_asset["uri"]).resolve().parent, self.root / "table")
        self.assertTrue((output.parent / table_asset["uri"]).is_file())
        for item in [*document.pictures, *document.tables, *document.pages.values()]:
            self.assertIsNotNone(item.image)
            self.assertTrue((output.parent / str(item.image.uri)).is_file())
            self.assertEqual((output.parent / str(item.image.uri)).resolve().parent, self.root / "media")
            self.assertTrue(Path(str(item.image.uri)).stem.isdecimal())

    def test_vlm_options_are_forwarded_to_the_combined_pipeline(self) -> None:
        for provider in ("deepseek", "qwen"):
            with self.subTest(provider=provider):
                document = DoclingDocument(name="test")
                document.add_text(label=DocItemLabel.TEXT, text="原文")
                picture = document.add_picture(
                    image=ImageRef.from_pil(Image.new("RGB", (12, 8), "white"), dpi=72),
                )
                picture.meta = PictureMeta(description=DescriptionMetaField(text="图片中的标注"))
                converter = Mock()
                converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
                params = parser.LmParams(
                    model="vision-model", provider=provider, url="https://models.example/v1/chat/completions/",
                    key="secret", temperature=0.25, max_tokens=4096,
                )
                with patch.object(parser, "DocumentConverter", return_value=converter) as factory:
                    result = parser.PDF(self.source, vlm_params=params).to_json()
                option = factory.call_args.kwargs["format_options"][parser.InputFormat.PDF]
                self.assertIs(option.pipeline_cls, parser._PdfPipeline)
                self.assertFalse(option.pipeline_options.do_ocr)
                api = option.pipeline_options.picture_description_options
                self.assertEqual(str(api.url), "https://models.example/v1/chat/completions")
                self.assertEqual(api.headers, {"Authorization": "Bearer secret"})
                self.assertEqual(api.params, params.to_params()["params"])
                self.assertEqual(result["texts"][0]["text"], "原文")
                self.assertEqual(document.pictures[0].meta.description.created_by, params.model)

    def test_partial_conversion_preserves_existing_json(self) -> None:
        output = self.source.with_suffix(".json")
        output.write_text('{"previous":true}', encoding="utf-8")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.PARTIAL_SUCCESS, errors=["incomplete"])
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "解析不完整"):
                parser.PDF(self.source).to_json()
        self.assertEqual(output.read_text(encoding="utf-8"), '{"previous":true}')

    def test_missing_picture_description_does_not_replace_existing_json(self) -> None:
        output = self.source.with_suffix(".json")
        output.write_text('{"previous":true}', encoding="utf-8")
        document = DoclingDocument(name="test")
        document.add_picture(image=ImageRef.from_pil(Image.new("RGB", (12, 8), "white"), dpi=72))
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        params = parser.LmParams(model="vision-model", provider="qwen", url="https://models.example/v1")
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "图片内容识别失败"):
                parser.PDF(self.source, vlm_params=params).to_json()
        self.assertEqual(output.read_text(encoding="utf-8"), '{"previous":true}')
        self.assertFalse((self.root / "media").exists())

    def test_invalid_inputs_fail_before_conversion(self) -> None:
        word = self.root / "input.docx"
        word.write_bytes(b"word")
        with patch.object(parser, "DocumentConverter") as converter:
            with self.assertRaises(FileNotFoundError):
                parser.PDF(self.root / "missing.pdf")
            with self.assertRaises(ValueError):
                parser.PDF(self.root)
            with self.assertRaises(ValueError):
                parser.PDF(word)
            with self.assertRaises(NotImplementedError):
                parser.Parser(self.source).to_json()
            converter.assert_not_called()
