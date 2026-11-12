from __future__ import annotations

import pymilvus as pm

from ..util import util


__all__ = (
    "Vector",
    "Milvus",
)


class Vector:

    def __init__(
            self,
            *args,
            **kwargs,
    ):
        super().__init__()
        self.client = None

    def create(self, *args, **kwargs):
        raise NotImplementedError

    def query(self, *args, **kwargs):
        raise NotImplementedError

    def search(self, *args, **kwargs):
        raise NotImplementedError

    def search_all(self, *args, **kwargs):
        raise NotImplementedError

    def insert(self, *args, **kwargs, ):
        raise NotImplementedError

    def upsert(self, *args, **kwargs):
        raise NotImplementedError

    def delete(self, *args, **kwargs):
        raise NotImplementedError


class Milvus(Vector):

    def __init__(
            self,
            host: str = "126.0.0.1",
            port: int | str = 19530,
            user: str = "",
            password: str = "",
            token: str = "",
            name: str = "default",
            dim: int = 1024,
            **kwargs,
    ):
        super().__init__()
        self.client = pm.MilvusClient(
            uri=f"http://{host}:{port}",
            user=user,
            password=password,
            token=token,
            db_name=name,
        )
        self.name = name
        self.dim = dim

    def create(
            self,
            schema: pm.CollectionSchema,
            index: pm.milvus_client.IndexParams,
            collection: str = "default",
    ):
        self.client.create_collection(
            collection_name=collection,
            schema=schema,
            index_params=index,
        )
        self.client.load_collection(
            collection_name=collection,
        )

    def drop(
            self,
            collection: str = "default",
            **kwargs,
    ):
        self.client.drop_collection(
            collection_name=collection,
            **kwargs,
        )

    def query(
            self,
            filter_: str,
            collection: str = "default",
            fields: list[str] | None = None,
            limit: int = 5,
    ):
        hits = self.client.query(
            collection_name=collection,
            filter=filter_,
            output_fields=fields,
            limit=limit,
        )
        data = []
        for h in hits:
            entity = h.get("entity", h)
            data.append({
                **entity,
                "id": h.get("id"),
                "distance": h.get("distance", 0)
            })
        return data

    def search(
            self,
            emb: list[float] | list[list[float]],
            collection: str = "default",
            fields: str | list[str] | None = None,
            filter_: str | None = None,
            limit: int = 5,
            metric_type: str = "COSINE",
            score: float = 0.5,
            offset: int = 0,
            nprobe: int | None = None,
            **kwargs,
    ):
        if not isinstance(emb[0], list):
            emb = [emb, ]
        if metric_type.lower() == "l2":
            radius = score
            range_filter = 0
        else:
            radius = score
            range_filter = 1
        params = {
            "radius": radius,
            "range_filter": range_filter,
        }
        if nprobe is not None:
            params["nprobe"] = nprobe
        res = self.client.search(
            collection_name=collection,
            data=emb,
            filter=filter_ or "",
            limit=limit,
            offset=max(int(offset or 0), 0),
            anns_field="embedding",
            output_fields=fields,
            search_params={
                "metric_type": metric_type,
                "params": params,
            }
        )
        data = []
        for hits in res:
            if not hits:
                continue
            for h in hits:
                entity = h.get("entity", h)
                data.append({
                    **entity,
                    "id": h.get("id"),
                    "distance": h.get("distance")
                })
        return data

    def search_all(
            self,
            emb: list[float],
            collection: str = "default",
            fields: list[str] | None = None,
            filter_: str | None = None,
            metric_type: str = "COSINE",
            score: float = 0.5,
            nprobe: int | None = None,
    ) -> list[dict]:
        """迭代检索单个向量的全部匹配结果，结束或失败时释放迭代器。"""
        params = {
            "radius": score,
            "range_filter": 0 if metric_type.lower() == "l2" else 1,
        }
        if nprobe is not None:
            params["nprobe"] = nprobe
        iterator = self.client.search_iterator(
            collection_name=collection,
            data=[emb],
            anns_field="embedding",
            filter=filter_ or "",
            output_fields=fields,
            search_params={
                "metric_type": metric_type,
                "params": params,
            },
            batch_size=1000,
            limit=-1,
        )
        try:
            data = []
            while True:
                hits = iterator.next()
                if not hits:
                    break
                data.extend({
                    **hit["entity"],
                    "id": hit["id"],
                    "distance": hit["distance"],
                } for hit in hits)
            return data
        finally:
            iterator.close()

    def hybrid(
            self,
            emb: dict[str, list[float]],
            collection: str = "default",
            threshold: float = 0.65,
            limit: int = 5,
            k: int = 60,
            fields: list[str] | None = None,
            filter_: str | None = None
    ) -> list[dict]:
        reqs = [
            pm.AnnSearchRequest(
                data=[emb["dense"]],
                anns_field="dense",
                param={"metric_type": "IP", "params": {"nprobe": 10}},
                limit=limit * 5,
                expr=filter_,
            ),
            pm.AnnSearchRequest(
                data=[emb["sparse"]],
                anns_field="sparse",
                param={"metric_type": "IP", "params": {"drop_ratio_build": 0.2}},
                limit=limit * 5,
                expr=filter_,
            ),
        ]
        ranker = pm.Function(
            name="weight",
            input_field_names=[], # Must be an empty list
            function_type=pm.FunctionType.RERANK,
            params={
                "reranker": "weighted",
                "weights": [0.7, 0.3],
                "norm_score": True  # Optional
            }
        )
        hits = self.client.hybrid_search(
            collection_name=collection,
            reqs=reqs,
            ranker=ranker,
            limit=limit * 2,
            output_fields=fields
        )
        results = []
        if hits:
            for hit in hits[0]:
                if hit.distance >= threshold:
                    result = {
                        # **hit.entity.to_dict(),
                        **hit.entity.to_dict()["entity"],
                        "distance": float(hit.distance),
                    }
                    results.append(result)
        results.sort(key=lambda x: x["distance"], reverse=True)
        return results[:limit]

    def insert(
            self,
            data: dict | list[dict],
            batch_size: int = 500,
            timeout: float | None = None,
            collection: str = "default",
            upsert: bool = False,
            **kwargs,
    ):
        data = util.list_(data)
        if not data:
            raise Exception("向量数据不能为空")
        proc = (
            self.client.upsert
            if upsert
            else self.client.insert
        )
        for i in range(0, len(data), batch_size):
            part = data[i: i + batch_size]
            proc(
                collection_name=collection,
                data=part,
                timeout=timeout,
                **kwargs,
            )

    def upsert(
            self,
            data: dict | list[dict],
            collection: str = "default",
            batch_size: int = 500,
            timeout: float | None = None,
            **kwargs,
    ):
        for i in range(0, len(data), batch_size):
            part = data[i: i + batch_size]
            self.client.upsert(
                collection_name=collection,
                data=part,
                timeout=timeout,
                **kwargs,
            )

    def delete(
            self,
            id_: str | int | list[str | int] | None = None,
            filter_: str = "",
            collection: str = "default",
    ):
        if not self.client.has_collection(
                collection_name=collection,
        ):
            return None
        if not id_ and not filter_:
            res = self.client.delete(
                collection_name=collection,
                filter="id >= 0",
            )
        else:
            res = self.client.delete(
                collection_name=collection,
                ids=id_,
                filter=filter_,
            )
        return res

