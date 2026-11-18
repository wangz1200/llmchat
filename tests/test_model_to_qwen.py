from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

import httpx
from langchain_qwq import ChatQwen

from app.shared.model import LLM


class ModelToQwenTests(TestCase):

    def invoke(self, *, url="http://models.example/v1", model_name="test-model", **options):
        payloads = []

        def respond(request):
            payload = json.loads(request.content)
            payloads.append(payload)
            if payload.get("stream"):
                chunk = {
                    "id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 0,
                    "model": model_name,
                    "choices": [{
                        "index": 0, "finish_reason": "stop",
                        "delta": {"role": "assistant", "content": "ok"},
                    }],
                }
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    content="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n",
                )
            return httpx.Response(200, json={
                "id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                "model": model_name,
                "choices": [{
                    "index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "ok"},
                }],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            model = LLM(provider="qwen", model=model_name, url=url, key="test-key", **options)
            with patch("app.shared.model.ChatQwen", side_effect=lambda **params: ChatQwen(**{**params, "http_client": client})):
                chat = model.to_qwen()
            self.assertEqual(chat.invoke("测试").content, "ok")
        self.assertEqual(len(payloads), 1)
        return chat, payloads[0]

    def test_defaults_are_selected_inside_to_qwen(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                _, payload = self.invoke(thinking=thinking)
                self.assertEqual(payload["model"], "test-model")
                self.assertEqual(payload["temperature"], 1.0 if thinking else 0.7)
                self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 16 * 1024)
                self.assertEqual(payload["enable_thinking"], thinking)
                self.assertEqual(payload["chat_template_kwargs"]["enable_thinking"], thinking)
                self.assertEqual(payload["top_p"], 0.95 if thinking else 0.8)
                self.assertEqual(payload["presence_penalty"], 0 if thinking else 1.5)
                self.assertEqual(payload["frequency_penalty"], 0)
                self.assertEqual(payload["top_k"], 20)
                self.assertEqual(payload["min_p"], 0)
                self.assertEqual(payload["repetition_penalty"], 1)

    def test_dashscope_thinking_flags_and_client_mode_match_configuration(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                chat, payload = self.invoke(
                    url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                    model_name="qwen3.5-122b-a10b",
                    thinking=thinking,
                )
                self.assertEqual(chat.enable_thinking, thinking)
                self.assertEqual(payload["enable_thinking"], thinking)
                self.assertEqual(payload["chat_template_kwargs"]["enable_thinking"], thinking)
                self.assertEqual(payload["stream"], thinking)

    def test_class_configuration_is_used_without_being_overwritten(self):
        original = deepcopy(LLM.QWEN_THINKING_SAMPLING)
        with patch.dict(LLM.QWEN_THINKING_SAMPLING, {
            "temperature": 0.9, "top_p": 0.85, "top_k": 12,
        }):
            configured = deepcopy(LLM.QWEN_THINKING_SAMPLING)
            _, payload = self.invoke(thinking=True)
            self.assertEqual(payload["temperature"], 0.9)
            self.assertEqual(payload["top_p"], 0.85)
            self.assertEqual(payload["top_k"], 12)
            _, overridden = self.invoke(thinking=True, temperature=0.2, top_p=0.5, top_k=7)
            self.assertEqual(overridden["temperature"], 0.2)
            self.assertEqual(overridden["top_p"], 0.5)
            self.assertEqual(overridden["top_k"], 7)
            self.assertEqual(LLM.QWEN_THINKING_SAMPLING, configured)
        self.assertEqual(LLM.QWEN_THINKING_SAMPLING, original)

    def test_explicit_parameters_control_sampling_and_backend_parameters(self):
        _, payload = self.invoke(
            temperature=0.3, max_tokens=128, top_p=0.6, presence_penalty=0,
            frequency_penalty=0, top_k=7, min_p=0.1, repetition_penalty=1.2,
        )
        for name, value in {
            "temperature": 0.3, "top_p": 0.6, "presence_penalty": 0,
            "frequency_penalty": 0, "top_k": 7, "min_p": 0.1,
            "repetition_penalty": 1.2,
        }.items():
            self.assertEqual(payload[name], value)
        self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 128)

    def test_explicit_zero_values_are_preserved(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                _, payload = self.invoke(
                    thinking=thinking, temperature=0, top_p=0,
                    presence_penalty=0, frequency_penalty=0, top_k=0,
                )
                self.assertEqual(payload["temperature"], 0)
                for name in ("top_p", "presence_penalty", "frequency_penalty", "top_k"):
                    self.assertEqual(payload[name], 0)

    def test_explicit_temperature_and_max_tokens_apply_in_both_modes(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                _, payload = self.invoke(thinking=thinking, temperature=0.35, max_tokens=512)
                self.assertEqual(payload["temperature"], 0.35)
                self.assertEqual(payload.get("max_tokens", payload.get("max_completion_tokens")), 512)

    def test_to_langchain_qwen_route_uses_the_current_adapter(self):
        model = LLM(provider="qwen", model="test-model", temperature=0, max_tokens=128, thinking=True)
        with patch("app.shared.model.ChatQwen", wraps=ChatQwen) as constructor:
            chat = model.to_langchain()
        self.assertIsInstance(chat, ChatQwen)
        params = constructor.call_args.kwargs
        self.assertEqual(params["temperature"], 0)
        self.assertEqual(params["max_tokens"], 128)
        self.assertTrue(params["enable_thinking"])
        self.assertTrue(params["extra_body"]["enable_thinking"])
        self.assertEqual(params["extra_body"]["chat_template_kwargs"]["enable_thinking"], True)
        self.assertEqual(params["top_p"], 0.95)

    def test_to_langchain_keeps_mode_defaults_when_options_are_omitted(self):
        for thinking in (False, True):
            with self.subTest(thinking=thinking):
                model = LLM(provider="qwen", model="test-model", thinking=thinking)
                with patch("app.shared.model.ChatQwen", wraps=ChatQwen) as constructor:
                    model.to_langchain()
                params = constructor.call_args.kwargs
                self.assertEqual(params["temperature"], 1.0 if thinking else 0.7)
                self.assertEqual(params["max_tokens"], 16 * 1024)
