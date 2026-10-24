from __future__ import annotations

import io
from pathlib import Path
from urllib.parse import urljoin

import httpx
from langchain_openai import ChatOpenAI
import openai
import requests
from langchain_deepseek import ChatDeepSeek
from langchain_qwq import ChatQwen

from .util import util

__all__ = (
    "Model",
    "Embedder",
    "EmbedderRemote",
    "Reranker",
    "LLM",
    "VLM",
)


class Model:

    def __init__(
            self,
            *args,
            **kwargs,
    ):
        super().__init__()
        self.client = None


class Embedder(Model):

    def __init__(
            self,
            *args,
            **kwargs,
    ):
        super().__init__()

    def __call__(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def compute_score(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def encode(
            self,
            text: str,
            **kwargs,
    ):
        raise NotImplementedError

    def embed(
            self,
            text: str | list[str],
            **kwargs,
    ):
        raise NotImplementedError

    def embedding(
            self,
            text: str | list[str],
            **kwargs,
    ):
        raise NotImplementedError


class EmbedderRemote(Embedder):

    def __init__(
            self,
            url: str = "http://127.0.0.1:9001/embedding",
            key: str = "",
            model: str = "",
            normalized: bool = True,
            **kwargs,
    ):
        super().__init__()
        self.url = url
        self.key = key
        self.model = model
        self.normalized = normalized

    @staticmethod
    def _parse_response(
            data: dict,
    ) -> dict:
        if not isinstance(data, dict):
            raise Exception("embedding 响应格式错误")
        if "code" in data:
            code = data.get("code", -1)
            if code != 0:
                raise Exception(data.get("msg", "embedding 请求失败"))
            payload = data.get("data", None)
            if isinstance(payload, dict) and "data" in payload:
                return payload
            if isinstance(payload, list):
                return {
                    "object": "list",
                    "model": data.get("model", ""),
                    "data": payload,
                    "usage": data.get("usage", {
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                    }),
                }
            raise Exception("embedding 响应 data 格式错误")
        if data.get("object") != "list" or "data" not in data:
            raise Exception("embedding 响应格式错误")
        return data

    def __call__(
            self,
            text: str | list[str],
            model: str | None = None,
            **kwargs
    ):
        res = requests.post(
            self.url,
            json={
                "input": text,
                "model": model or self.model,
                "normalized": self.normalized,
            },
            proxies={"http": "", "https": ""},
        )
        return self._parse_response(res.json())

    def compute_score(
            self,
            field: str,
            list_: str | list[str],
    ):
        url = urljoin(self.url + "/", "score")
        res = requests.post(
            url,
            json={
                "word": field,
                "text": list_,
            },
            proxies={"http": "", "https": ""},
        )
        j = res.json()
        code = j["code"]
        if code != 0:
            raise Exception(j["msg"])
        data = j["data"]
        return data

    def encode(
            self,
            text: str,
            **kwargs,
    ) -> list[dict]:
        return self(text, **kwargs)["data"]

    def embed(
            self,
            text: str | list[str],
            normalized: bool = True,
            **kwargs,
    ):
        res = requests.post(
            self.url,
            json={
                "input": text,
                "normalized": normalized,
                "model": kwargs.get("model", self.model),
            },
            proxies={"http": "", "https": ""},
        )
        return self._parse_response(res.json())

    def embedding(
            self,
            text: str | list[str],
            normalized: bool = True,
            **kwargs,
    ):
        return self.embed(
            text=text,
            normalized=normalized,
        )


class Reranker(Model):

    def __init__(
            self,
            url: str,
            key: str = "",
            model: str = ""
    ) -> None:
        super().__init__()
        self.url = url
        self.key = key
        self.model = model

    def __call__(
            self,
            query: str,
            text: str | list[str],
            top_n: int = 5,
    ) -> list[dict]:
        documents = [
            str(item or "")
            for item in util.list_(text)
        ]
        if not documents:
            raise ValueError("重排序文本不能为空")
        top_n = int(top_n or 0) or len(documents)
        res = requests.post(
            url=self.url,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
            },
            json={
                "model": self.model,
                "query": query,
                "documents": documents,
                "top_n": min(top_n, len(documents)),
            },
            proxies={"http": "", "https": ""},
        )
        j = res.json()
        if "results" not in j:
            error = j.get("error") or {}
            raise Exception(error.get("message") or "重排序请求失败")
        data = []
        for item in j["results"]:
            data.append({
                "index": int(item.get("index", 0)),
                "score": float(item.get("relevance_score") or 0),
            })
        return data


class LLM(Model):

    QWEN_THINKING_SAMPLING = {
        "temperature": 1.0,
        "top_p": 0.95,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 0.0,
        "frequency_penalty": 0.0,
        "repetition_penalty": 1.0,
    }

    QWEN_NON_THINKING_SAMPLING = {
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 1.5,
        "frequency_penalty": 0.0,
        "repetition_penalty": 1.0,
    }

    @classmethod
    def qwen_sampling_params(
            cls,
            temperature: float | None = None,
            thinking: bool = True,
    ) -> dict:
        """Qwen3.6 official sampling defaults.

        Omit the parameter to use the recommended thinking/non-thinking
        defaults. An explicit zero is passed through as greedy sampling.
        """
        params = dict(
            cls.QWEN_THINKING_SAMPLING
            if thinking
            else cls.QWEN_NON_THINKING_SAMPLING
        )
        if temperature is not None:
            params["temperature"] = temperature
        return params

    @staticmethod
    def qwen_extra_body(
            params: dict,
            thinking: bool = True,
    ) -> dict:
        chat_template_kwargs = {
            "enable_thinking": thinking,
        }
        if thinking:
            # Qwen3.6 recommends preserving previous thinking in multi-turn
            # chats to avoid repeated reasoning and improve coherence.
            chat_template_kwargs["preserve_thinking"] = True
        return {
            "top_k": params["top_k"],
            "min_p": params["min_p"],
            "repetition_penalty": params["repetition_penalty"],
            "chat_template_kwargs": chat_template_kwargs,
        }

    def __init__(
            self,
            url: str = "http://127.0.0.1:10000/v1",
            key: str = "EMPTY",
            model: str = "default",
            max_tokens: int = 8 * 1024,
            temperature: float = 0.6,
            presence_penalty: float | None = None,
            frequency_penalty: float | None = None,
    ):
        super().__init__()
        self.url=url
        self.key=key
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.presence_penalty = presence_penalty
        self.frequency_penalty = frequency_penalty
        self.client = openai.OpenAI(
            base_url=url,
            api_key=key,
            http_client=httpx.Client(
                base_url=self.url, verify=False
            ) if self.url.lower().startswith("https") else None,
        )

    def chat(
            self,
            messages: dict | list[dict],
            max_tokens: int = 0,
            stream: bool = True,
            temperature: float = 0,
            presence_penalty: float | None = None,
            frequency_penalty: float | None = None,
            **kwargs,
    ):
        messages = util.list_(messages)
        return self.client.chat.completions.create(
            messages=messages,
            model=self.model,
            max_tokens=max_tokens or self.max_tokens,
            temperature=temperature or self.temperature,
            presence_penalty=presence_penalty or self.presence_penalty,
            frequency_penalty=frequency_penalty or self.frequency_penalty,
            stream=stream,
            **kwargs,
        )

    def extract_structured(
            self,
            messages: dict | list[dict],
            max_tokens: int = 0,
            temperature: float = 0,
            thinking: bool = False,
            **kwargs,
    ) -> dict | None:
        """直接调用模型做结构化提取，单次请求完成抽取。

        绕过 LangChain agent 回路，显式关闭思考模式。
        API 异常直接抛出；仅 JSON 解析失败时返回 None。
        """
        messages = util.list_(messages)
        extra_body = {
            "chat_template_kwargs": {"enable_thinking": thinking},
        }
        completion = self.client.chat.completions.create(
            messages=messages,
            model=self.model,
            max_tokens=max_tokens or self.max_tokens,
            temperature=temperature,
            extra_body=extra_body,
            stream=False,
        )
        content = completion.choices[0].message.content
        if not content:
            return None
        return self._safe_json(content)

    @staticmethod
    def _safe_json(text: str):
        """从 LLM 响应文本中安全提取 JSON（对象、数组均可）。"""
        import json
        text = (text or "").strip()
        # 去掉 markdown 代码块包裹
        for head, tail in (("```json", "```"), ("```", "```")):
            if text.startswith(head):
                idx = text.find(tail, len(head))
                if idx > 0:
                    text = text[len(head):idx].strip()
                break
        # 尝试直接解析（对象或数组）
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 尝试从文本中定位 JSON 片段：找最外层的 { 或 [
        for start_ch, end_ch in (("{", "}"), ("[", "]")):
            start = text.find(start_ch)
            if start < 0:
                continue
            depth = 0
            for i in range(start, len(text)):
                ch = text[i]
                if ch == start_ch:
                    depth += 1
                elif ch == end_ch:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start:i + 1])
                        except json.JSONDecodeError:
                            break
                elif ch == '"':
                    # 跳过字符串内的括号
                    j = i + 1
                    while j < len(text):
                        if text[j] == '\\':
                            j += 2
                            continue
                        if text[j] == '"':
                            i = j
                            break
                        j += 1
            break
        return None

    def to_openai(
        self,
        temperature: float | None = None,
        max_tokens: int = 0,
        thinking: bool = True,
    ):
        params = self.qwen_sampling_params(
            temperature=temperature,
            thinking=thinking,
        )
        llm = ChatOpenAI(
            base_url=self.url,
            api_key=self.key,
            model=self.model,
            temperature=params["temperature"],
            timeout=None,
            max_tokens=max_tokens or self.max_tokens,
            top_p=params["top_p"],
            presence_penalty=params["presence_penalty"],
            frequency_penalty=params["frequency_penalty"],
            extra_body=self.qwen_extra_body(
                params=params,
                thinking=thinking,
            ),
            http_client=httpx.Client(verify=False) if self.url.startswith("https") else None,
        )
        return llm

    def to_qwen(
        self,
        temperature: float | None = None,
        max_tokens: int = 0,
        thinking: bool = True,
    ):
        params = self.qwen_sampling_params(
            temperature=temperature,
            thinking=thinking,
        )
        llm = ChatQwen(
            base_url=self.url,
            api_key=self.key,
            model=self.model,
            temperature=params["temperature"],
            timeout=None,
            max_tokens=max_tokens or self.max_tokens,
            top_p=params["top_p"],
            presence_penalty=params["presence_penalty"],
            frequency_penalty=params["frequency_penalty"],
            extra_body=self.qwen_extra_body(
                params=params,
                thinking=thinking,
            ),
            http_client=httpx.Client(verify=False) if self.url.startswith("https") else None,
        )
        return llm

    def to_deepseek(
        self,
        temperature: float | None = None,
        max_tokens: int = 0,
        thinking: bool = True,
    ):
        """Create a LangChain model for DeepSeek's OpenAI-compatible API."""
        return ChatDeepSeek(
            base_url=self.url,
            api_key=self.key,
            model=self.model,
            temperature=self.temperature if temperature is None else temperature,
            timeout=None,
            max_tokens=max_tokens or self.max_tokens,
            extra_body={
                "thinking": {
                    "type": "enabled" if thinking else "disabled",
                },
            },
            http_client=httpx.Client(verify=False) if self.url.startswith("https") else None,
        )


class VLM(LLM):

    EXT_TO_MIME = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
        "gif": "image/gif",
        "svg": "image/svg+xml",
    }
    PROMPT = """描述这张图片。"""

    def __init__(
            self,
            url: str = "http://127.0.0.1:10000/v1",
            key: str = "EMPTY",
            model: str = "default",
            max_tokens: int = 1024 * 8,
            temperature: float = 0,
            presence_penalty: float | None = None,
            frequency_penalty: float | None = None,
    ):
        super().__init__(
            url=url,
            key=key,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            presence_penalty=presence_penalty,
            frequency_penalty=frequency_penalty,
        )

    def extract(
            self,
            file_path: str | Path,
            prompt: str = "",
            temperature: float = 0,
            max_tokens: int = 0,
            presence_penalty: float = 0,
            frequency_penalty: float = 0,
            **kwargs,
    ):
        b64 = util.image.base64_(
            file_path=file_path,
        )
        ext = Path(file_path).suffix.lower().lstrip(".")
        mime = self.EXT_TO_MIME.get(ext, None)
        if not mime:
            raise ValueError(f"不支持的图片类型: .{ext}")
        b64 = f"data:{mime};base64," + b64
        prompt = prompt or "简单描述图片内容。"
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": prompt,
                    },
                ],
            },
        ]
        params = self.qwen_sampling_params(
            temperature=temperature if temperature > 0 else None,
            thinking=False,
        )
        res = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            stream=False,
            temperature=params["temperature"],
            max_tokens=max_tokens or self.max_tokens,
            presence_penalty=presence_penalty or params["presence_penalty"],
            frequency_penalty=frequency_penalty or params["frequency_penalty"],
            top_p=params["top_p"],
            extra_body=self.qwen_extra_body(
                params=params,
                thinking=False,
            ),
        )
        ret = res.choices[0].message.content
        return ret
