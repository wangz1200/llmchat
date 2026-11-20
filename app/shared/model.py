from __future__ import annotations

from ipaddress import ip_address
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import httpx
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
from langchain_qwq import ChatQwen


__all__ = (
    "Model",
    "Embedder",
    "Reranker",
    "LLM",
)


class _ChatDeepSeek(ChatDeepSeek):

    def _get_request_payload(
            self,
            input_: LanguageModelInput,
            *,
            stop: list[str] | None = None,
            **kwargs: Any,
    ) -> dict:
        payload = super()._get_request_payload(
            input_, 
            stop=stop, 
            **kwargs
        )
        if payload.get("tools"):
            # DeepSeek 工具调用续轮需要带回助手消息的思考内容。
            messages = self._convert_input(input_).to_messages()
            for message, item in zip(messages, payload["messages"], strict=True):
                if (
                    item["role"] == "assistant" and 
                    "reasoning_content" in message.additional_kwargs
                ):
                    item["reasoning_content"] = message.additional_kwargs["reasoning_content"]
        return payload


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
            url: str = "http://127.0.0.1:9001/embedding",
            key: str = "",
            model: str = "",
            normalized: bool = True,
            timeout: float = 120,
            verify: bool = True,
    ):
        super().__init__()
        self.url = url
        self.key = key
        self.model = model
        self.normalized = normalized
        self.timeout = timeout
        self.verify = verify

    def _parse_response(
            self,
            data: dict,
        ) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Embedding 响应格式错误")
        if "code" in data:
            if data["code"] != 0:
                raise ValueError(data.get("msg") or "Embedding 请求失败")
            payload = data.get("data")
            if isinstance(payload, list):
                return {
                    "object": "list",
                    "model": data.get("model", ""),
                    "data": payload,
                    "usage": data.get("usage", {}),
                }
            data = payload
        if (
            not isinstance(data, dict) or 
            not isinstance(data.get("data"), list)
        ):
            raise ValueError("Embedding 响应 data 格式错误")
        return data

    def _post(self, url: str, payload: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        response = httpx.post(
            url,
            headers=headers,
            json=payload,
            timeout=self.timeout,
            verify=self.verify,
            trust_env=False,
        )
        response.raise_for_status()
        return response.json()

    def embed(
            self,
            text: str | list[str],
            normalized: bool | None = None,
            model: str | None = None,
    ) -> dict:
        return self._parse_response(self._post(self.url, {
            "input": text,
            "model": self.model if model is None else model,
            "normalized": self.normalized if normalized is None else normalized,
        }))

    def compute_score(
            self,
            field: str,
            list_: str | list[str],
    ):
        result = self._post(
            url=urljoin(self.url.rstrip("/") + "/", "score"),
            payload={
                "word": field,
                "text": list_,
            },
        )
        if result.get("code") != 0:
            raise ValueError(result.get("msg") or "相似度计算失败")
        return result["data"]


class Reranker(Model):

    def __init__(
            self,
            url: str,
            key: str = "",
            model: str = "",
            timeout: float = 120,
            verify: bool = True,
    ):
        super().__init__()
        self.url = url
        self.key = key
        self.model = model
        self.timeout = timeout
        self.verify = verify

    def __call__(
            self,
            query: str,
            text: str | list[str],
            top_n: int = 5,
    ) -> list[dict]:
        documents = [text] if isinstance(text, str) else list(text or [])
        if not documents:
            raise ValueError("重排序文本不能为空")
        documents = [
            str(item or "") for item in documents
        ]
        top_n = int(top_n or len(documents))
        if top_n < 0:
            raise ValueError("top_n 不能为负数")
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        response = httpx.post(
            self.url,
            headers=headers,
            json={
                "model": self.model,
                "query": query,
                "documents": documents,
                "top_n": min(top_n, len(documents)),
            },
            timeout=self.timeout,
            verify=self.verify,
            trust_env=False,
        )
        response.raise_for_status()
        result = response.json()
        if (
            not isinstance(result, dict) or 
            not isinstance(result.get("results"), list)
        ):
            error = (
                result.get("error") 
                if isinstance(result, dict) 
                else None
            )
            message = (
                error.get("message") 
                if isinstance(error, dict) 
                else error
            )
            raise ValueError(message or "重排序响应格式错误")
        return [
            {
                "index": int(item["index"]), 
                "score": float(item["relevance_score"])
            } for item in result["results"]
        ]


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
            verify: bool = True,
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
        self.verify = verify

    def _ssl_options(self) -> dict:
        host = urlsplit(self.url).hostname or ""
        try:
            address = ip_address(host)
            internal = address.is_private or address.is_loopback
        except ValueError:
            internal = host == "localhost"
        if self.verify and not internal:
            return {}
        return {
            "http_client": httpx.Client(verify=self.verify, trust_env=not internal),
            "http_async_client": httpx.AsyncClient(verify=self.verify, trust_env=not internal),
        }

    def copy(
            self,
            **kwargs: Any,
    ) -> LLM:
        options = {
            "provider": self.provider,
            "model": self.model,
            "url": self.url,
            "key": self.key,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "thinking": self.thinking,
            "top_p": self.top_p,
            "top_k": self.top_k,
            "min_p": self.min_p,
            "presence_penalty": self.presence_penalty,
            "frequency_penalty": self.frequency_penalty,
            "repetition_penalty": self.repetition_penalty,
            "verify": self.verify,
        }
        options.update(kwargs)
        return type(self)(**options)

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
        return ChatQwen(**params, **self._ssl_options())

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
        return _ChatDeepSeek(**params, **self._ssl_options())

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
        return ChatOpenAI(**params, **self._ssl_options())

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
