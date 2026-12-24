from __future__ import annotations

from ipaddress import ip_address
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import httpx
from docling.datamodel.vlm_engine_options import ApiVlmEngineOptions, VlmEngineType
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
from langchain_qwq import ChatQwen
from pydantic import AnyUrl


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
            **kwargs,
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
            *args: Any,
            **kwargs: Any,
    ) -> None:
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
    ) -> None:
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
        headers = (
            {"Authorization": f"Bearer {self.key}"} if self.key else {}
        )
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
        return self._parse_response(
            self._post(
                self.url,
                {
                    "input": text,
                    "model": (
                        self.model if model is None else model
                    ),
                    "normalized": (
                        self.normalized if normalized is None else normalized
                    ),
                },
            ),
        )

    def compute_score(
            self,
            field: str,
            list_: str | list[str],
    ) -> Any:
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
    ) -> None:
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
        documents = (
            [text] if isinstance(text, str) else list(text or [])
        )
        if not documents:
            raise ValueError("重排序文本不能为空")
        documents = [
            str(item or "")
            for item in documents
        ]
        top_n = int(top_n or len(documents))
        if top_n < 0:
            raise ValueError("top_n 不能为负数")
        headers = (
            {"Authorization": f"Bearer {self.key}"} if self.key else {}
        )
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
                result.get("error") if isinstance(result, dict) else None
            )
            message = (
                error.get("message") if isinstance(error, dict) else error
            )
            raise ValueError(message or "重排序响应格式错误")
        return [
            {
                "index": int(item["index"]),
                "score": float(item["relevance_score"]),
            }
            for item in result["results"]
        ]


class LLM(Model):

    MAX_TOKENS = 16 * 1024
    DEFAULT_REASONING_EFFORT = "high"
    REASONING_EFFORTS = (
        "low", "medium", "high", "xhigh", "max"
    )

    QWEN_35_THINKING_BUDGETS = {
        "low": 1024,
        "medium": 2048,
        "high": 4096,
        "xhigh": 8192,
        "max": 16384,
    }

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
            use_responses_api: bool | None = None,
            reasoning_effort: str = DEFAULT_REASONING_EFFORT,
    ) -> None:
        super().__init__()
        self.provider = provider
        self.model = model
        self.url = url
        self.key = key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.thinking = thinking
        self.reasoning_effort = reasoning_effort
        self.top_p = top_p
        self.top_k = top_k
        self.min_p = min_p
        self.presence_penalty = presence_penalty
        self.frequency_penalty = frequency_penalty
        self.repetition_penalty = repetition_penalty
        self.verify = verify
        self.use_responses_api = use_responses_api

    def _ssl_options(
            self,
            **kwargs: Any,
    ) -> dict:
        host = urlsplit(kwargs.get("base_url", self.url)).hostname or ""
        try:
            address = ip_address(host)
            internal = address.is_private or address.is_loopback
        except ValueError:
            internal = host == "localhost"
        if (
            self.verify and
            not internal
        ):
            return {}
        return {
            "http_client": (
                kwargs["http_client"] if "http_client" in kwargs else httpx.Client(
                    verify=self.verify,
                    trust_env=not internal,
                )
            ),
            "http_async_client": (
                kwargs["http_async_client"] if "http_async_client" in kwargs else httpx.AsyncClient(
                    verify=self.verify,
                    trust_env=not internal,
                )
            ),
        }

    def _get_reasoning_effort(
            self,
            **kwargs: Any,
    ) -> str:
        effort = kwargs.get("reasoning_effort", self.reasoning_effort)
        if effort not in self.REASONING_EFFORTS:
            raise ValueError(f"不支持的 reasoning_effort: {effort!r}")
        return effort

    def _thinking_params(self, provider: str, thinking: bool) -> dict:
        return {
            "qwen": {
                "enable_thinking": thinking,
                "chat_template_kwargs": {"enable_thinking": thinking},
            },
            "deepseek": {"thinking": {"type": "enabled" if thinking else "disabled"}},
            "openai": {},
        }[provider]

    def to_qwen(
            self,
            **kwargs: Any,
    ) -> ChatQwen:
        base_url = kwargs.get("base_url", self.url)
        model = kwargs.get("model", self.model)
        thinking = kwargs.get("thinking", self.thinking)
        sampling = (
            self.QWEN_THINKING_SAMPLING if thinking else self.QWEN_NON_THINKING_SAMPLING
        ).copy()
        for name, default in sampling.items():
            value = getattr(self, name)
            sampling[name] = kwargs.get(name, default if value is None else value)
        extra_body = {
            **self._thinking_params("qwen", thinking),
            "top_k": sampling.pop("top_k"),
            "min_p": sampling.pop("min_p"),
            "repetition_penalty": sampling.pop("repetition_penalty"),
        }
        if thinking:
            chat_template_kwargs = extra_body["chat_template_kwargs"]
            chat_template_kwargs["preserve_thinking"] = True
            effort = self._get_reasoning_effort(**kwargs)
            host = urlsplit(base_url).hostname or ""
            dashscope = host.endswith((".aliyuncs.com", ".alibabacloud.com"))
            if model.startswith(("qwen3.8-", "qwen38-")):
                if effort in ("high", "max"):
                    effort = "xhigh"
                if dashscope:
                    extra_body["reasoning_effort"] = effort
                else:
                    chat_template_kwargs["reasoning_effort"] = effort
            elif (
                dashscope and
                model.startswith("qwen3.5-")
            ):
                extra_body["thinking_budget"] = self.QWEN_35_THINKING_BUDGETS[effort]
        max_tokens = kwargs.get("max_tokens", self.max_tokens)
        params = {
            "base_url": base_url,
            "api_key": kwargs.get("api_key", self.key),
            "model": model,
            "max_tokens": (
                self.MAX_TOKENS if not max_tokens else max_tokens
            ),
            "timeout": kwargs.get("timeout"),
            "enable_thinking": thinking,
            **sampling,
            "extra_body": extra_body,
            **self._ssl_options(**kwargs),
        }
        return ChatQwen(**params)

    def to_deepseek(
            self,
            **kwargs: Any,
    ) -> ChatDeepSeek:
        thinking = kwargs.get("thinking", self.thinking)
        sampling = (
            self.DEEPSEEK_THINKING_SAMPLING if thinking else self.DEEPSEEK_NON_THINKING_SAMPLING
        ).copy()
        for name, default in sampling.items():
            value = getattr(self, name)
            sampling[name] = kwargs.get(name, default if value is None else value)
        max_tokens = kwargs.get("max_tokens", self.max_tokens)
        params = {
            "base_url": kwargs.get("base_url", self.url),
            "api_key": kwargs.get("api_key", self.key),
            "model": kwargs.get("model", self.model),
            "max_tokens": (
                self.MAX_TOKENS if not max_tokens else max_tokens
            ),
            "timeout": kwargs.get("timeout"),
            **sampling,
            "presence_penalty": kwargs.get("presence_penalty", self.presence_penalty),
            "frequency_penalty": kwargs.get("frequency_penalty", self.frequency_penalty),
            "extra_body": self._thinking_params("deepseek", thinking),
            **self._ssl_options(**kwargs),
        }
        if thinking:
            effort = self._get_reasoning_effort(**kwargs)
            params["reasoning_effort"] = (
                "high" if effort in ("medium", "xhigh") else effort
            )
        return _ChatDeepSeek(**params)

    def to_openai(
            self,
            **kwargs: Any,
    ) -> ChatOpenAI:
        max_tokens = kwargs.get("max_tokens", self.max_tokens)
        use_responses_api = kwargs.get("use_responses_api", self.use_responses_api)
        params = {
            "base_url": kwargs.get("base_url", self.url),
            "api_key": kwargs.get("api_key", self.key),
            "model": kwargs.get("model", self.model),
            "max_tokens": (
                self.MAX_TOKENS if not max_tokens else max_tokens
            ),
            "timeout": kwargs.get("timeout"),
            "use_responses_api": use_responses_api,
            "store": (
                False if use_responses_api else None
            ),
            **self._ssl_options(**kwargs),
        }
        if use_responses_api:
            params["reasoning"] = {"effort": self._get_reasoning_effort(**kwargs)}
        else:
            params["temperature"] = kwargs.get("temperature", self.temperature)
            params["top_p"] = kwargs.get("top_p", self.top_p)
            params["presence_penalty"] = kwargs.get("presence_penalty", self.presence_penalty)
            params["frequency_penalty"] = kwargs.get("frequency_penalty", self.frequency_penalty)
        return ChatOpenAI(**params)

    def to_docling(
            self,
            **kwargs: Any,
    ) -> ApiVlmEngineOptions:
        base_url = kwargs.get("base_url", self.url).rstrip("/").removesuffix("/chat/completions")
        api_key = kwargs.get("api_key", self.key)
        thinking = kwargs.get("thinking", self.thinking)
        temperature = kwargs.get("temperature", self.temperature)
        params = {
            "model": kwargs.get("model", self.model),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens) or self.MAX_TOKENS,
            **self._thinking_params(self.provider, thinking),
        }
        if temperature is not None:
            params["temperature"] = temperature
        return ApiVlmEngineOptions(
            engine_type=VlmEngineType.API,
            url=AnyUrl(f"{base_url}/chat/completions"),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            params=params,
            timeout=kwargs.get("timeout", 120),
        )

    def to_langchain(
            self,
            **kwargs: Any,
    ) -> BaseChatModel:
        match self.provider:
            case "qwen":
                return self.to_qwen(**kwargs)
            case "deepseek":
                return self.to_deepseek(**kwargs)
            case "openai":
                return self.to_openai(**kwargs)
            case _:
                raise ValueError(f"不支持的模型提供方: {self.provider}")


class VLM(LLM):

    ...
