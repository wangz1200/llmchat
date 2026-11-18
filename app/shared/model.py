from __future__ import annotations

import io
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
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

    def _parse_response(
            self,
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
            proxies={
                "http": "",
                "https": "",
            },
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
            proxies={
                "http": "",
                "https": "",
            },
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
            proxies={
                "http": "",
                "https": "",
            },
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
            proxies={
                "http": "",
                "https": "",
            },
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

    DEEPSEEK_THINKING_SAMPLING = {
        "temperature": None,
        "top_p": 1.0,
    }

    DEEPSEEK_NON_THINKING_SAMPLING = {
        "temperature": 1.0,
        "top_p": 1.0,
    }

    def __init__(
            self,
            provider: Literal["openai", "qwen", "deepseek"],
            model: str = "default",
            url: str = "http://127.0.0.1:10000/v1",
            key: str = "EMPTY",
            temperature: float | None = None,
            max_tokens: int = 16 * 1024,
            thinking: bool = False,
            top_p: float | None = None,
            top_k: int | None = None,
            min_p: float | None = None,
            presence_penalty: float | None = None,
            frequency_penalty: float | None = None,
            repetition_penalty: float | None = None,
    ):
        super().__init__()
        self.provider = provider
        self.model = model
        self.url = url
        self.key = key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.thinking = thinking
        self.top_p = top_p
        self.top_k = top_k
        self.min_p = min_p
        self.presence_penalty = presence_penalty
        self.frequency_penalty = frequency_penalty
        self.repetition_penalty = repetition_penalty

    def to_qwen(
        self,
    ) -> ChatQwen:
        defaults = (
            self.QWEN_THINKING_SAMPLING if self.thinking else self.QWEN_NON_THINKING_SAMPLING
        )
        params = {
            "base_url": self.url,
            "api_key": self.key,
            "model": self.model,
            "temperature": (
                defaults["temperature"] if self.temperature is None else self.temperature
            ),
            "max_tokens": self.max_tokens,
            "timeout": None,
            "enable_thinking": self.thinking,
            "top_p": (
                defaults["top_p"] if self.top_p is None else self.top_p
            ),
            "presence_penalty": (
                defaults["presence_penalty"] if self.presence_penalty is None else self.presence_penalty
            ),
            "frequency_penalty": (
                defaults["frequency_penalty"] if self.frequency_penalty is None else self.frequency_penalty
            ),
        }
        chat_template_kwargs = {
            "enable_thinking": self.thinking,
        }
        if self.thinking:
            chat_template_kwargs["preserve_thinking"] = True
        extra_body = {
            "enable_thinking": self.thinking,
            "chat_template_kwargs": chat_template_kwargs,
        }
        for name, value in {
            "top_k": self.top_k,
            "min_p": self.min_p,
            "repetition_penalty": self.repetition_penalty,
        }.items():
            if value is not None:
                extra_body[name] = value
            else:
                extra_body.setdefault(name, defaults[name])
        params["extra_body"] = extra_body
        params["http_client"] = (
            httpx.Client(verify=False)
            if self.url.startswith("https")
            else None
        )
        return ChatQwen(**params)

    def to_deepseek(
        self,
    ) -> ChatDeepSeek:
        defaults = (
            self.DEEPSEEK_THINKING_SAMPLING if self.thinking else self.DEEPSEEK_NON_THINKING_SAMPLING
        )
        params = {
            "base_url": self.url,
            "api_key": self.key,
            "model": self.model,
            "temperature": (
                defaults["temperature"] if self.temperature is None else self.temperature
            ),
            "max_tokens": self.max_tokens,
            "timeout": None,
            "top_p": (
                defaults["top_p"] if self.top_p is None else self.top_p
            ),
            "presence_penalty": self.presence_penalty,
            "frequency_penalty": self.frequency_penalty,
        }
        extra_body = {
            "thinking": {
                "type": (
                    "enabled" if self.thinking else "disabled"
                ),
            },
        }
        params["extra_body"] = extra_body
        params["http_client"] = (
            httpx.Client(verify=False)
            if self.url.startswith("https")
            else None
        )
        return ChatDeepSeek(**params)

    def to_openai(
        self,
    ) -> ChatOpenAI:
        params = {
            "base_url": self.url,
            "api_key": self.key,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "timeout": None,
            "top_p": self.top_p,
            "presence_penalty": self.presence_penalty,
            "frequency_penalty": self.frequency_penalty,
        }
        params["http_client"] = (
            httpx.Client(verify=False)
            if self.url.startswith("https")
            else None
        )
        return ChatOpenAI(**params)

    def to_langchain(
        self,
    ) -> BaseChatModel:
        match self.provider:
            case "qwen":
                return self.to_qwen()
            case "deepseek":
                return self.to_deepseek()
            case "openai":
                return self.to_openai()
            case _:
                raise ValueError(f"不支持的模型提供方: {self.provider}")


class VLM(LLM):

    ...
