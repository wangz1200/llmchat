"""Milvus collection 定义和初始化。"""

from __future__ import annotations

import pymilvus as pm

from app.state import State


class VectorStore:
    """Milvus collection store 基类。"""

    type = ""

    @classmethod
    def index(cls, client: pm.MilvusClient):
        index = client.prepare_index_params()
        index.add_index(
            field_name="embedding",
            index_name="embedding_index",
            index_type="IVF_FLAT",
            metric_type="COSINE",
            params={"nlist": 128},
        )
        return index

    @classmethod
    def columns(
            cls,
            client: pm.MilvusClient,
            dim: int,
    ):
        raise NotImplementedError

    @staticmethod
    def embedding_dim(description: dict) -> int | None:
        for field in description.get("fields", []):
            if field.get("name") != "embedding":
                continue
            value = (field.get("params") or {}).get("dim")
            return int(value) if value is not None else None
        return None

    @classmethod
    def init_collection(
            cls,
            state: State,
            name: str,
            dim: int,
    ) -> bool:
        """幂等创建并加载 collection；返回是否新建。"""
        if state.vector is None:
            raise ValueError("vector 数据库连接未初始化")
        client = state.vector.client
        if client.has_collection(collection_name=name):
            description = client.describe_collection(
                collection_name=name,
            )
            actual_dim = cls.embedding_dim(description)
            if actual_dim is not None and actual_dim != dim:
                raise ValueError(
                    f"Milvus collection {name!r} 向量维度不一致: "
                    f"配置={dim}, 实际={actual_dim}"
                )
            client.load_collection(
                collection_name=name,
            )
            return False

        schema, index = cls.columns(
            client=client,
            dim=dim,
        )
        client.create_collection(
            collection_name=name,
            schema=schema,
            index_params=index,
        )
        client.load_collection(
            collection_name=name,
        )
        return True


class KbVectorStore(VectorStore):
    """文件和文件切片使用的知识库 collection。"""

    type = "kb"

    @classmethod
    def columns(
            cls,
            client: pm.MilvusClient,
            dim: int,
    ):
        schema = pm.MilvusClient.create_schema(
            auto_id=False,
            enable_dynamic_field=False,
        )
        schema.add_field(
            field_name="id",
            datatype=pm.DataType.INT64,
            is_primary=True,
            auto_increment=False,
        )
        schema.add_field(
            field_name="pid",
            datatype=pm.DataType.INT64,
            default_value=0,
        )
        schema.add_field(
            field_name="embedding",
            datatype=pm.DataType.FLOAT_VECTOR,
            dim=dim,
        )
        schema.add_field(
            field_name="type",
            datatype=pm.DataType.VARCHAR,
            max_length=65535,
            default_value="unknown",
        )
        schema.add_field(
            field_name="file_id",
            datatype=pm.DataType.INT64,
            default_value=0,
        )
        schema.add_field(
            field_name="text",
            datatype=pm.DataType.VARCHAR,
            max_length=65535,
            default_value="无",
        )
        return schema, cls.index(client)


def init(
        state: State,
    ) -> dict[str, bool]:
    stores = {
        KbVectorStore.type: KbVectorStore,
    }
    initialized = {}
    for collection in state.config.vector.collection:
        store = stores.get(collection.type)
        if store is None:
            raise ValueError(
                f"不支持的 vector collection 类型: {collection.type!r}"
            )
        initialized[collection.name] = store.init_collection(
            state=state,
            name=collection.name,
            dim=collection.dim,
        )
    return initialized


__all__ = ["VectorStore", "KbVectorStore", "init"]
