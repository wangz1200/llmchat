from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

import yaml

from app import shared


def _database_password(
        settings: dict,
) -> str:
    """优先从本机独立的密码文件读取，兼容已有的内联配置。"""
    path = settings.get("password_file")
    if not path:
        return settings.get("password") or ""
    password = Path(path).expanduser().read_text(encoding="utf-8").rstrip("\r\n")
    if not password:
        raise ValueError(f"数据库密码文件为空: {path}")
    return password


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
class KB:

    url: str = ""


@dataclass
class Domain:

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
    schema: str = ""
    ssl_mode: str = ""

    def create(self):
        inst = None
        database_type = self.type.strip().lower()
        ssl_args = {"sslmode": self.ssl_mode} if self.ssl_mode else {}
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
                    schema=self.schema,
                    ssl_args=ssl_args,
                )
            case "kingbase" | "kingbasees":
                inst = shared.db.Kingbase(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    name=self.name,
                    driver=self.driver,
                    schema=self.schema,
                    ssl_args=ssl_args,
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
class Embedder:

    type: str
    url: str
    key: str
    model: str
    normalized: bool

    def create(self):
        inst = shared.model.Embedder(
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
    provider: str = "qwen"
    temperature: float | None = None
    max_tokens: int = 16 * 1024
    thinking: bool = False
    top_p: float | None = None
    top_k: int | None = None
    min_p: float | None = None
    presence_penalty: float | None = None
    frequency_penalty: float | None = None
    repetition_penalty: float | None = None
    verify: bool = True
    use_responses_api: bool | None = None
    reasoning_effort: str = shared.model.LLM.DEFAULT_REASONING_EFFORT

    def __post_init__(self):
        self.type = self.type.strip().lower()
        if self.type == "vlm":
            self.type = "llm"
        self.provider = self.provider.strip().lower()
        if self.provider not in {"openai", "qwen", "deepseek"}:
            raise ValueError(f"模型 {self.name} 的 provider 不支持: {self.provider}")
        for name in ("thinking", "verify"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"模型 {self.name} 的 {name} 必须是布尔值")
        if self.use_responses_api is not None and not isinstance(self.use_responses_api, bool):
            raise ValueError(f"模型 {self.name} 的 use_responses_api 必须是布尔值或 null")
        if self.reasoning_effort not in shared.model.LLM.REASONING_EFFORTS:
            raise ValueError(f"模型 {self.name} 的 reasoning_effort 不支持: {self.reasoning_effort!r}")

    @property
    def family(self) -> str:
        return self.provider

    def create(self):
        if self.type != "llm":
            raise ValueError(f"模型 {self.name} 的 type 不支持: {self.type}")
        return shared.model.LLM(
            provider=self.provider,
            model=self.model,
            url=self.url,
            key=self.key,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            thinking=self.thinking,
            top_p=self.top_p,
            top_k=self.top_k,
            min_p=self.min_p,
            presence_penalty=self.presence_penalty,
            frequency_penalty=self.frequency_penalty,
            repetition_penalty=self.repetition_penalty,
            verify=self.verify,
            use_responses_api=self.use_responses_api,
            reasoning_effort=self.reasoning_effort,
        )


@dataclass
class Config:

    root: Root
    server: Server
    domain: Domain
    dao: DAO
    vector: Vector
    graph: Graph
    redis: Redis
    embedder: Embedder
    reranker: Reranker
    lm: dict[str, LM] = field(default_factory=dict)
    kb: KB = field(default_factory=KB)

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
            db_url=str(domain_data.get("db_url") or "").strip(),
        )
        kb_data = data.get("kb", {})
        if not isinstance(kb_data, dict):
            raise ValueError("配置中的 kb 段必须是对象")
        kb = KB(
            url=str(kb_data.get("url") or "").strip(),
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
            password=_database_password(dao_data),
            name=dao_data["name"],
            schema=str(dao_data.get("schema") or "").strip(),
            ssl_mode=str(dao_data.get("ssl_mode") or "").strip(),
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
            password=_database_password(vector_data),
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
                provider=str(lm_data.get("provider") or lm_data.get("family") or "qwen"),
                temperature=lm_data.get("temperature"),
                max_tokens=lm_data.get("max_tokens", 16 * 1024),
                thinking=lm_data.get("thinking", False),
                top_p=lm_data.get("top_p"),
                top_k=lm_data.get("top_k"),
                min_p=lm_data.get("min_p"),
                presence_penalty=lm_data.get("presence_penalty"),
                frequency_penalty=lm_data.get("frequency_penalty"),
                repetition_penalty=lm_data.get("repetition_penalty"),
                verify=lm_data.get("verify", True),
                use_responses_api=lm_data.get("use_responses_api"),
                reasoning_effort=lm_data.get("reasoning_effort", LM.reasoning_effort),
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
            embedder=embedder,
            reranker=reranker,
            lm=lm_dict,
            kb=kb,
        )
