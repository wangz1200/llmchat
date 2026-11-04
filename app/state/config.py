from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

import yaml

from app import shared


@dataclass
class Root:

    path: str = ""


@dataclass
class Server:

    host: str
    port: int
    secret_key: str
    token_key: str
    debug: bool = False
    public_url: str = ""


@dataclass
class Domain:

    kb_url: str = ""
    db_url: str = ""


@dataclass
class DAO:

    type: str
    driver: str
    host: str
    port: int
    user: str
    password: str
    name: str

    def create(self):
        inst = None
        database_type = self.type.strip().lower()
        match database_type:
            case "mysql":
                inst = shared.db.MySQL(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name,
                    driver=self.driver,
                )
            case "postgres" | "postgresql":
                inst = shared.db.Postgres(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name,
                    driver=self.driver,
                )
            case "kingbase" | "kingbasees":
                inst = shared.db.Kingbase(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name,
                    driver=self.driver,
                )
            case _:
                raise ValueError(f"不支持的数据库类型: {self.type!r}")
        return inst


@dataclass
class VectorCollection:

    name: str
    type: str = ""
    dim: int = 1024


@dataclass
class Vector:

    local: bool
    type: str
    use_gpu: bool
    device: int
    host: str
    port: int
    name: str
    user: str = ""
    password: str = ""
    dim: int = 1024
    collection: list[VectorCollection] = field(default_factory=list)

    def create(self):
        inst = None
        match self.type.lower():
            case "milvus":
                inst = shared.db.Milvus(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name,
                    dim=self.dim,
                )
            case _:
                raise NotImplementedError
        return inst


@dataclass
class Graph:

    enabled: bool = False
    type: str = "neo4j"
    host: str = "127.0.0.1"
    port: int = 7687
    user: str = "neo4j"
    password: str = "neo4j"
    name: str = "default"

    def create(self):
        inst = None
        match self.type.lower():
            case "neo4j":
                inst = shared.db.Neo4j(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name
                )
            case _:
                raise NotImplementedError
        return inst


@dataclass
class Redis:

    host: str
    port: int | str
    password: str = ""
    db: int = 0
    name: str = "default"

    def create(self):
        inst = shared.db.Redis(
            host=self.host,
            port=self.port,
            password=self.password,
            db=self.db
        )
        return inst


@dataclass
class MCP:

    host: str = "127.0.0.1"
    port: int | str | None = None
    user: str = ""
    password: str = ""
    workers: int = 1

    def create(self):
        inst = shared.mcp.MCP(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password
        )
        return inst


@dataclass
class Embedder:

    type: str
    url: str
    key: str
    model: str
    normalized: bool

    def create(self):
        inst = shared.model.EmbedderRemote(
            url=self.url,
            key=self.key,
            model=self.model,
            normalized=self.normalized
        )
        return inst


@dataclass
class Reranker:

    type: str
    url: str
    key: str
    model: str
    use_gpu: bool
    device: str
    normalized: bool

    def create(self):
        inst = shared.model.Reranker(
            url=self.url,
            key=self.key,
            model=self.model,
        )
        return inst


@dataclass
class LM:

    type: str
    name: str
    model: str
    url: str
    key: str
    max_tokens: int
    temperature: float
    family: str = "qwen"

    def create(self):
        inst = None
        match self.type.lower():
            case "llm":
                inst = shared.model.LLM(
                    url=self.url,
                    key=self.key,
                    model=self.model,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature
                )
            case "vlm":
                inst = shared.model.VLM(
                    url=self.url,
                    key=self.key,
                    model=self.model,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature
                )
            case _:
                raise NotImplementedError
        return inst


@dataclass
class Config:

    root: Root
    server: Server
    domain: Domain
    dao: DAO
    vector: Vector
    graph: Graph
    redis: Redis
    mcp: MCP
    embedder: Embedder
    reranker: Reranker
    lm: dict[str, LM] = field(default_factory=dict)

    @classmethod
    def load_from_yaml(
            cls,
            file_path: str | Path,
    ) -> Config:
        with Path(file_path).open(
            mode="r", encoding="utf-8"
        ) as file:
            data = yaml.safe_load(file)
        root = Root(path=data["root"]["path"])
        server = Server(
            host=data["server"]["host"],
            port=int(os.getenv("LLMCHAT_SERVER_PORT") or data["server"]["port"]),
            secret_key=data["server"]["secret_key"],
            token_key=data["server"]["token_key"],
            debug=data["server"].get("debug", False),
            public_url=str(data["server"].get("public_url") or "").strip(),
        )
        domain_data = data.get("domain") or {}
        if not isinstance(domain_data, dict):
            raise ValueError("配置中的 domain 段必须是对象")
        domain = Domain(
            kb_url=str(domain_data.get("kb_url") or "").strip(),
            db_url=str(domain_data.get("db_url") or "").strip(),
        )
        dao_data = data.get("dao")
        if not isinstance(dao_data, dict):
            raise ValueError("配置缺少 dao 段")
        dao = DAO(
            type=dao_data["type"],
            driver=dao_data["driver"],
            host=dao_data["host"],
            port=dao_data["port"],
            user=dao_data["user"],
            password=dao_data["password"],
            name=dao_data["name"]
        )
        vector_data = data["vector"]
        collection_data = vector_data.get("collection") or []
        collections = [
            VectorCollection(
                name=str(item["name"]).strip(),
                type=str(item.get("type", "")).strip(),
                dim=int(item.get("dim") or vector_data.get("dim") or 1024),
            )
            for item in collection_data
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ]
        vector_dim = int(
            vector_data.get("dim")
            or (collections[0].dim if collections else 1024)
        )
        vector = Vector(
            local=vector_data["local"],
            type=vector_data["type"],
            use_gpu=vector_data["use_gpu"],
            device=vector_data["device"],
            host=vector_data["host"],
            port=vector_data["port"],
            name=vector_data["name"],
            dim=vector_dim,
            user=vector_data.get("user", "") or "",
            password=vector_data.get("password", "") or "",
            collection=collections,
        )
        graph_data = data.get("graph") or {}
        graph = Graph(
            enabled=bool(graph_data.get("enabled", False)),
            type=graph_data.get("type", "neo4j"),
            host=graph_data.get("host", "127.0.0.1"),
            port=int(graph_data.get("port", 7687)),
            user=graph_data.get("user", "neo4j"),
            password=graph_data.get("password", "neo4j"),
            name=graph_data.get("name", "default"),
        )
        redis = Redis(
            host=data["redis"]["host"],
            port=data["redis"]["port"],
            password=data["redis"]["password"],
            name=data["redis"]["name"],
        )
        mcp = MCP(
            host=data["mcp"]["host"],
            port=data["mcp"]["port"],
            user=data["mcp"].get("user", ""),
            password=data["mcp"].get("password", ""),
            workers=data["mcp"].get("workers", 1),
        )
        embedder = Embedder(
            type=data["embedder"]["type"],
            url=data["embedder"]["url"],
            key=data["embedder"]["key"],
            model=data["embedder"]["model"],
            normalized=data["embedder"]["normalized"]
        )
        reranker = Reranker(
            type=data["reranker"]["type"],
            url=data["reranker"]["url"],
            key=data["reranker"]["key"],
            model=data["reranker"]["model"],
            use_gpu=data["reranker"]["use_gpu"],
            device=data["reranker"]["device"],
            normalized=data["reranker"]["normalized"]
        )
        lm_dict = {}
        for lm_data in data["lm"]:
            lm = LM(
                type=lm_data["type"],
                name=lm_data["name"],
                model=lm_data["model"],
                url=lm_data["url"],
                key=lm_data["key"],
                max_tokens=lm_data["max_tokens"],
                temperature=lm_data["temperature"],
                family=str(lm_data.get("family") or "qwen").strip().lower(),
            )
            lm_dict[lm.name] = lm
        return cls(
            root=root,
            server=server,
            domain=domain,
            dao=dao,
            vector=vector,
            graph=graph,
            redis=redis,
            mcp=mcp,
            embedder=embedder,
            reranker=reranker,
            lm=lm_dict
        )
