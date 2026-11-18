import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx
from langchain_core.messages import AIMessage
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
from langchain_qwq import ChatQwen
from PIL import Image

from app.shared.file.parser import extract_image_info
from app.shared.model import VLM


class ExtractImageDescriptionTests(TestCase):

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "测试图片.png"
        Image.new("RGB", (32, 20), "red").save(self.source)

    def test_image_bytes_reach_each_provider_with_the_correct_mime_type(self):
        for provider, native_class in {
            "openai": ChatOpenAI, "qwen": ChatQwen, "deepseek": ChatDeepSeek,
        }.items():
            with self.subTest(provider=provider):
                payloads = []

                def respond(request):
                    payloads.append(json.loads(request.content))
                    return httpx.Response(200, json={
                        "id": "chatcmpl-image", "object": "chat.completion", "created": 0,
                        "model": "vision-model",
                        "choices": [{
                            "index": 0, "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "  图中文字：产量100m³。\n"},
                        }],
                    })

                with httpx.Client(transport=httpx.MockTransport(respond)) as client:
                    vlm = VLM(
                        provider=provider, model="vision-model", url="http://models.example/v1", key="test-key",
                        temperature=0, max_tokens=256, thinking=True,
                    )
                    with patch(
                        f"app.shared.model.{native_class.__name__}",
                        side_effect=lambda **params: native_class(**{**params, "http_client": client}),
                    ):
                        description = extract_image_info(str(self.source), vlm)
                self.assertEqual(description, "图中文字：产量100m³。")
                self.assertEqual(len(payloads), 1)
                self.assertEqual(payloads[0]["temperature"], 0)
                self.assertEqual(payloads[0].get("max_tokens", payloads[0].get("max_completion_tokens")), 256)
                if provider == "qwen":
                    self.assertTrue(payloads[0]["enable_thinking"])
                    self.assertTrue(payloads[0]["chat_template_kwargs"]["enable_thinking"])
                elif provider == "deepseek":
                    self.assertEqual(payloads[0]["thinking"], {"type": "enabled"})
                content = payloads[0]["messages"][1]["content"]
                data_url = next(block["image_url"]["url"] for block in content if block["type"] == "image_url")
                header, encoded = data_url.split(",", 1)
                self.assertEqual(header, "data:image/png;base64")
                self.assertEqual(base64.b64decode(encoded), self.source.read_bytes())

    def test_detects_the_actual_format_instead_of_the_filename_extension(self):
        renamed = self.root / "picture.jpg"
        renamed.write_bytes(self.source.read_bytes())
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.return_value = AIMessage(content="图片说明")
        self.assertEqual(extract_image_info(renamed, vlm), "图片说明")
        messages = vlm.to_langchain.return_value.invoke.call_args.args[0]
        self.assertTrue(messages[1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_returns_text_blocks_without_reasoning_content(self):
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.return_value = AIMessage(content=[
            {"type": "reasoning", "reasoning": "内部推理"},
            {"type": "text", "text": "表格内容\n"},
            {"type": "text", "text": "项目A：100"},
        ])
        self.assertEqual(extract_image_info(self.source, vlm), "表格内容\n项目A：100")

    def test_missing_and_unsupported_images_do_not_call_the_model(self):
        vlm = Mock()
        with self.assertRaises(FileNotFoundError):
            extract_image_info(self.root / "missing.png", vlm)
        unsupported = self.root / "picture.bmp"
        Image.new("RGB", (32, 20), "blue").save(unsupported)
        with self.assertRaisesRegex(ValueError, "不支持的图片格式"):
            extract_image_info(unsupported, vlm)
        vlm.to_langchain.assert_not_called()

    def test_empty_results_and_model_errors_are_not_hidden(self):
        vlm = Mock()
        vlm.to_langchain.return_value.invoke.return_value = AIMessage(content=" \n")
        with self.assertRaisesRegex(ValueError, "图片内容提取为空"):
            extract_image_info(self.source, vlm)
        vlm.to_langchain.return_value.invoke.side_effect = RuntimeError("识别失败")
        with self.assertRaisesRegex(RuntimeError, "识别失败"):
            extract_image_info(self.source, vlm)
