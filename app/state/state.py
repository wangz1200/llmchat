from __future__ import annotations

from pathlib import Path

from app import shared
from . import config


class State:

    def __init__(self):
        self.config: config.Config | None = None
        self.dao: shared.db.dao.DAO | None = None
        self.vector: shared.db.vector.Vector | None = None
        self.graph: shared.db.graph.Graph | None = None
        self.redis: shared.db.cache.Redis | None = None
        self.embedder: shared.model.Embedder | None = None
        self.reranker: shared.model.Reranker | None = None
        self.lm: dict = {}

    @property
    def public_dir(self) -> Path:
        default_root = Path(__file__).resolve().parents[2]
        root_path = (
            (self.config.root.path or "").strip() 
            if self.config and self.config.root 
            else ""
        )
        if not root_path:
            base_dir = default_root
        else:
            configured = Path(root_path).expanduser()
            base_dir = (
                configured 
                if configured.is_absolute() 
                else (default_root / configured).resolve()
            )
        return base_dir / "public"

    @property
    def file_dir(self) -> Path:
        return self.public_dir / "files"

    @property
    def kb_url(self) -> str:
        """获取知识库文件权限查询地址。"""
        if self.config is None:
            raise RuntimeError("系统配置尚未初始化")
        return self.config.kb.url

    @property
    def public_url(self) -> str:
        if self.config is None:
            raise RuntimeError("系统配置尚未初始化")
        server = self.config.server
        configured = str(server.public_url or "").strip().rstrip("/")
        if configured:
            return configured
        host = str(server.host or "").strip()
        if host in {"", "0.0.0.0", "::"}:
            host = "127.0.0.1"
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{server.port}"

    def init_from_config(
            self,
            config: config.Config
    ) -> None:
        self.config = config
        self.dao = config.dao.create()
        self.vector = config.vector.create()
        self.graph = config.graph.create() if config.graph.enabled else None
        self.redis = config.redis.create()
        self.embedder = config.embedder.create()
        self.reranker = config.reranker.create()
        for n, c in config.lm.items():
            self.lm[n] = c.create()

    @classmethod
    def create_config_from_yaml(
            cls,
            file_path: str | Path,
    ) -> config.Config:
        return config.Config.load_from_yaml(
            file_path=file_path,
        )

    def deepcopy(self) -> State:
        s = State()
        s.init_from_config(self.config)
        return s

    @classmethod
    def load_from_config_file(
            cls,
            file_path: str | Path,
    ) -> State:
        cfg = cls.create_config_from_yaml(
            file_path=file_path,
        )
        state = cls()
        state.init_from_config(cfg)
        return state
