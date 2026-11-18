from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

import httpx
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
from langchain_qwq import ChatQwen

from app.shared.model import LLM


class ModelToLangchainTests(TestCase):

    def model(self, provider="openai", **options):
        return LLM(
            provider=provider,
            url="http://models.example/v1", key="test-key", model="review-model",
            **options,
        )

    def invoke(self, instance, messages=None, method="to_langchain"):
        native_class = {
            "openai": ChatOpenAI, "qwen": ChatQwen, "deepseek": ChatDeepSeek,
        }[instance.provider]
        requests = []

        def respond(request):
            self.assertEqual(str(request.url), "http://models.example/v1/chat/completions")
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                "model": "review-model",
                "choices": [{
                    "index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "ok"},
                }],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            def create(**kwargs):
                return native_class(**{**kwargs, "http_client": client})

            with patch(f"app.shared.model.{native_class.__name__}", side_effect=create):
                chat = getattr(instance, method)()
            self.assertIsInstance(chat, native_class)
            result = chat.invoke(messages or [{"role": "user", "content": "测试"}])
            self.assertEqual(result.content, "ok")
        self.assertEqual(len(requests), 1)
        return requests[0]

    def test_default_openai_uses_api_sampling_defaults_without_provider_specific_fields(self):
        for method in ("to_openai", "to_langchain"):
            with self.subTest(method=method):
                payload = self.invoke(self.model(), method=method)
                self.assertEqual(payload["model"], "review-model")
                for name in ("temperature", "top_p", "presence_penalty", "frequency_penalty"):
                    self.assertNotIn(name, payload)
                self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 16 * 1024)
                for key in ("thinking", "chat_template_kwargs", "top_k", "min_p", "repetition_penalty"):
                    self.assertNotIn(key, payload)

    def test_thinking_formats_are_specific_to_each_provider(self):
        for provider in ("qwen", "deepseek"):
            for thinking in (False, True):
                with self.subTest(provider=provider, thinking=thinking):
                    payload = self.invoke(self.model(provider, thinking=thinking))
                    if provider == "qwen":
                        self.assertNotIn("thinking", payload)
                        self.assertEqual(payload["enable_thinking"], thinking)
                        self.assertEqual(payload["chat_template_kwargs"]["enable_thinking"], thinking)
                        self.assertEqual("preserve_thinking" in payload["chat_template_kwargs"], thinking)
                        self.assertEqual(payload["top_k"], 20)
                        self.assertEqual(payload["top_p"], 0.95 if thinking else 0.8)
                    else:
                        self.assertEqual(payload["thinking"], {"type": "enabled" if thinking else "disabled"})
                        self.assertNotIn("chat_template_kwargs", payload)
                        self.assertNotIn("top_k", payload)

    def test_zero_temperature_and_zero_penalties_are_not_replaced(self):
        for provider in ("openai", "qwen", "deepseek"):
            with self.subTest(provider=provider):
                payload = self.invoke(
                    self.model(
                        provider, temperature=0, max_tokens=128,
                        presence_penalty=0, frequency_penalty=0,
                    ),
                )
                self.assertEqual(payload["temperature"], 0)
                self.assertEqual(payload["presence_penalty"], 0)
                self.assertEqual(payload["frequency_penalty"], 0)
                self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 128)

    def test_qwen_defaults_to_non_thinking_with_profile_penalties(self):
        payload = self.invoke(self.model("qwen"))
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(payload["presence_penalty"], 1.5)
        self.assertEqual(payload["frequency_penalty"], 0)

    def test_adapter_keeps_multimodal_messages(self):
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}},
            {"type": "text", "text": "提取图片内容"},
        ]
        for provider in ("openai", "qwen", "deepseek"):
            with self.subTest(provider=provider):
                payload = self.invoke(
                    self.model(provider),
                    messages=[{"role": "user", "content": content}],
                )
                self.assertEqual(payload["messages"][0]["content"], content)

    def test_common_sampling_parameters_are_forwarded_to_each_provider(self):
        for provider in ("openai", "qwen", "deepseek"):
            with self.subTest(provider=provider):
                payload = self.invoke(
                    self.model(
                        provider, temperature=0.25, max_tokens=256,
                        top_p=0.6, presence_penalty=0.3, frequency_penalty=0.2,
                    ),
                )
                self.assertEqual(payload["temperature"], 0.25)
                self.assertEqual(payload["top_p"], 0.6)
                self.assertEqual(payload["presence_penalty"], 0.3)
                self.assertEqual(payload["frequency_penalty"], 0.2)
                self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 256)

    def test_direct_deepseek_uses_mode_defaults_from_class_configuration(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                payload = self.invoke(self.model("deepseek", thinking=thinking), method="to_deepseek")
                self.assertEqual(payload["thinking"], {"type": "enabled" if thinking else "disabled"})
                self.assertEqual(payload["max_tokens"], 16 * 1024)
                self.assertEqual(payload["top_p"], 1.0)
                if thinking:
                    self.assertNotIn("temperature", payload)
                else:
                    self.assertEqual(payload["temperature"], 1.0)
                for name in ("presence_penalty", "frequency_penalty", "chat_template_kwargs"):
                    self.assertNotIn(name, payload)

    def test_deepseek_configuration_can_be_changed_without_being_overwritten(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                defaults = LLM.DEEPSEEK_THINKING_SAMPLING if thinking else LLM.DEEPSEEK_NON_THINKING_SAMPLING
                original = deepcopy(defaults)
                with patch.dict(defaults, {"temperature": 0.4, "top_p": 0.98}):
                    payload = self.invoke(self.model("deepseek", thinking=thinking))
                    self.assertEqual(payload["temperature"], 0.4)
                    self.assertEqual(payload["top_p"], 0.98)
                    overridden = self.invoke(self.model("deepseek", thinking=thinking, temperature=0, top_p=0.99))
                    self.assertEqual(overridden["temperature"], 0)
                    self.assertEqual(overridden["top_p"], 0.99)
                    self.assertEqual(defaults, {"temperature": 0.4, "top_p": 0.98})
                self.assertEqual(defaults, original)

    def test_direct_deepseek_preserves_explicit_parameters_in_both_modes(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                options = {
                    "thinking": thinking, "temperature": 0, "max_tokens": 128,
                    "top_p": 0.6, "presence_penalty": 0, "frequency_penalty": 0,
                }
                instance = self.model("deepseek", **options)
                direct = self.invoke(instance, method="to_deepseek")
                routed = self.invoke(instance)
                self.assertEqual(direct, routed)
                self.assertEqual(direct["thinking"], {"type": "enabled" if thinking else "disabled"})
                for name in ("temperature", "max_tokens", "top_p", "presence_penalty", "frequency_penalty"):
                    self.assertEqual(direct[name], options[name])

    def test_unknown_instance_provider_fails_explicitly(self):
        with patch("app.shared.model.ChatOpenAI") as constructor:
            with self.assertRaisesRegex(ValueError, "不支持的模型提供方"):
                self.model("unknown").to_langchain()
        constructor.assert_not_called()
