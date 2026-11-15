import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from docling.datamodel.base_models import InputFormat
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
from docx import Document
from PIL import Image
from pypdf import PdfWriter
from requests import Response

from app.shared.file import parser


class VlmRequestParamsTests(TestCase):

    def model(self, *, model: str = "custom-vision", url: str = "https://models.example/v1") -> Mock:
        return Mock(model=model, url=url, key="test-key", max_tokens=4096)

    def check_thinking(self, params: dict, provider: str, thinking: bool) -> None:
        self.assertNotIn("extra_body", params)
        expected = {
            "deepseek": {"thinking": {"type": "enabled" if thinking else "disabled"}},
            "qwen": {"enable_thinking": thinking},
        }[provider]
        for field in ("thinking", "enable_thinking", "chat_template_kwargs"):
            if field in expected:
                self.assertEqual(params[field], expected[field])
            else:
                self.assertNotIn(field, params)

    def test_auto_detection_identifies_deepseek_and_qwen(self) -> None:
        cases = (
            ("custom-vision", "https://api.deepseek.com", "deepseek"),
            ("DeepSeek-Flash", "https://models.example/v1", "deepseek"),
            ("custom-vision", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen"),
            ("custom-vision", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen"),
            ("custom-vision", "https://workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", "qwen"),
            ("Qwen/Qwen3.5-27B", "http://localhost:8000/v1", "qwen"),
        )
        for name, url, provider in cases:
            with self.subTest(model=name, url=url):
                params = parser._vlm_request_params(self.model(model=name, url=url), temperature=0)
                self.check_thinking(params, provider, False)
                self.assertEqual(params["temperature"], 0)

    def test_thinking_toggle_and_explicit_provider_work_for_custom_model_alias(self) -> None:
        for provider in ("deepseek", "qwen"):
            for thinking in (False, True):
                with self.subTest(provider=provider, thinking=thinking):
                    params = parser._vlm_request_params(self.model(), provider=provider, thinking=thinking, temperature=0.3)
                    self.check_thinking(params, provider, thinking)
                    self.assertEqual(params["temperature"], 0.3)

    def test_sampling_parameters_are_shared_without_mutating_input(self) -> None:
        vlm = self.model()
        extra = {"max_tokens": 2048, "top_p": 0.8, "chat_template_kwargs": {"custom_option": "value"}}
        original = deepcopy(extra)
        word = parser._document_format_option(InputFormat.DOCX, vlm, provider="qwen", temperature=0, vlm_params=extra)
        pdf = parser._visual_format_option(InputFormat.PDF, vlm, provider="qwen", temperature=0, vlm_params=extra)
        params = word.pipeline_options.picture_description_options.params
        self.assertEqual(params, pdf.pipeline_options.vlm_options.engine_options.params)
        self.assertEqual(params["max_tokens"], 2048)
        self.assertEqual(params["top_p"], 0.8)
        self.assertEqual(params["temperature"], 0)
        self.assertFalse(params["enable_thinking"])
        self.assertEqual(params["chat_template_kwargs"], {"custom_option": "value"})
        self.assertEqual(pdf.pipeline_options.vlm_options.model_spec.max_new_tokens, 2048)
        self.assertEqual(extra, original)

    def test_none_vlm_does_not_enable_model_requests(self) -> None:
        with patch.object(parser, "_vlm_request_params") as params:
            pdf = parser._visual_format_option(InputFormat.PDF, None, thinking=True, provider="deepseek")
            word = parser._document_format_option(InputFormat.DOCX, None, thinking=True, provider="deepseek")
        params.assert_not_called()
        self.assertIs(pdf.pipeline_cls, StandardPdfPipeline)
        self.assertFalse(word.pipeline_options.do_picture_description)

    def test_unknown_provider_does_not_guess_thinking_format(self) -> None:
        params = parser._vlm_request_params(self.model())
        for field in ("thinking", "enable_thinking", "chat_template_kwargs"):
            self.assertNotIn(field, params)
        with self.assertRaisesRegex(ValueError, "provider"):
            parser._vlm_request_params(self.model(), thinking=True)
        with self.assertRaisesRegex(ValueError, "接口类型"):
            parser._vlm_request_params(self.model(), provider="invalid")

    def test_all_vlm_routes_send_parameters_in_the_final_http_body(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "image.png"
            Image.new("RGB", (48, 32), "red").save(image)
            pdf = root / "document.pdf"
            with PdfWriter() as writer:
                writer.add_blank_page(width=200, height=100)
                writer.write(pdf)
            word = root / "document.docx"
            document = Document()
            document.add_picture(str(image))
            document.save(word)
            routes = [
                (parser.convert_pdf_to_json, pdf, "json"),
                (parser.convert_pdf_to_html, pdf, "html"),
                (parser.convert_image_to_json, image, "json"),
                (parser.convert_image_to_html, image, "html"),
                (parser.convert_docx_to_json, word, "json"),
                (parser.convert_docx_to_html, word, "html"),
            ]
            routes += [(parser.convert_file_to_json, source, "json") for source in (pdf, image, word)]
            routes += [(parser.convert_file_to_html, source, "html") for source in (pdf, image, word)]
            for index, (convert, source, output_format) in enumerate(routes):
                provider = ("deepseek", "qwen")[index % 2]
                thinking = bool(index % 2)
                with self.subTest(route=convert.__name__, source=source.suffix, provider=provider):
                    text = "图片识别结果" if source == word else '<div data-label="Text" data-bbox="0 0 1000 1000">图片识别结果</div>'
                    response = Response()
                    response.status_code = 200
                    response.headers["content-type"] = "application/json"
                    response._content = json.dumps({
                        "id": "test-vlm-parameters",
                        "created": 0,
                        "object": "chat.completion",
                        "model": "custom-vision",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                    }, ensure_ascii=False).encode("utf-8")
                    output = root / "output" / f"result-{index}.{output_format}"
                    kwargs = {"thinking": True} if thinking else {}
                    with patch("requests.Session.post", return_value=response) as request:
                        result = convert(
                            source,
                            output,
                            vlm=self.model(),
                            temperature=0.25,
                            provider=provider,
                            vlm_params={"max_tokens": 2048, "top_p": 0.8},
                            **kwargs,
                        )
                    request.assert_called_once()
                    params = request.call_args.kwargs["json"]
                    self.check_thinking(params, provider, thinking)
                    self.assertEqual(params["temperature"], 0.25)
                    self.assertEqual(params["max_tokens"], 2048)
                    self.assertEqual(params["top_p"], 0.8)
                    self.assertEqual(params["model"], "custom-vision")
                    self.assertEqual(params["messages"][0]["content"][0]["type"], "image_url")
                    self.assertTrue(output.is_file())
                    self.assertIn("图片识别结果", str(result))
