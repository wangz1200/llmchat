"""全局状态管理

State 类用于管理应用的全局状态，包括：
- 配置 (config)
- 数据库连接 (dao, vector, graph, redis)
- AI 模型 (embedder, reranker, lm)
"""

from __future__ import annotations

from pathlib import Path

from app import shared
from app import store
from . import config


class State:
    """全局状态类

    管理应用运行时的所有共享资源和配置。
    通过 init_from_config() 方法从配置初始化各项连接。

    Attributes:
        config: 应用配置
        dao: MySQL 数据库连接
        vector: Milvus 向量库连接
        graph: Neo4j 图数据库连接
        redis: Redis 连接
        embedder: 嵌入模型
        reranker: 重排序模型
        lm: 大语言模型字典
    """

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
    def file_dir(self) -> Path:
        """文件存储目录"""
        default_root = Path(__file__).resolve().parents[2]
        root_path = (self.config.root.path or "").strip() if self.config and self.config.root else ""

        if not root_path:
            base_dir = default_root
        else:
            configured = Path(root_path).expanduser()
            base_dir = configured if configured.is_absolute() else (default_root / configured).resolve()

        return base_dir / "public" / "files"

    @property
    def public_url(self) -> str:
        """返回供外部访问当前 HTTP 服务的根地址。"""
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
        """从配置初始化状态

        Args:
            config: 应用配置对象
        """
        self.config = config
        self.dao = config.dao.create()
        self.vector = config.vector.create()
        # 图数据库实现保留为可选能力，默认不开启，避免启动时连接 Neo4j。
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
        """从 YAML 文件加载配置

        Args:
            file_path: 配置文件路径

        Returns:
            配置对象
        """
        return config.Config.load_from_yaml(
            file_path=file_path,
        )

    def deepcopy(self) -> State:
        """创建状态的深拷贝

        用于在独立进程中创建新的状态实例（如任务处理器）。

        Returns:
            新的 State 实例
        """
        s = State()
        s.init_from_config(self.config)
        return s

    @classmethod
    def load_from_config_file(
            cls,
            file_path: str | Path,
    ) -> State:
        """从配置文件加载并初始化 State

        Args:
            file_path: 配置文件路径（YAML格式）

        Returns:
            已初始化的 State 实例
        """
        # 加载配置
        cfg = cls.create_config_from_yaml(
            file_path=file_path,
        )

        # 创建并初始化 State
        state = cls()
        state.init_from_config(cfg)

        return state
