from __future__ import annotations

from urllib.parse import urljoin

import requests

from .model import Model
from .util import util


__all__ = (
    "Embedder",
    "EmbedderRemote",
    "Reranker",
)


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
