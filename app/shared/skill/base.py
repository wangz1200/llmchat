from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
import re
from typing import Any, ClassVar

import yaml


@dataclass
class Skill:
    NAME_PATTERN: ClassVar[re.Pattern] = re.compile(
        r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
    RESOURCE_DIRS: ClassVar[tuple[str, ...]] = (
        "scripts",
        "references",
        "assets",
    )

    name: str
    title: str
    description: str
    keywords: list[str]
    folder: Path
    prompt: str
    mcp: dict[str, dict[str, Any]] = field(default_factory=dict)
    frontmatter: dict[str, Any] = field(default_factory=dict)
    agents: dict[str, Any] = field(default_factory=dict)
    interface: dict[str, Any] = field(default_factory=dict)
    policy: dict[str, Any] = field(default_factory=dict)
    allowed_tools: list[str] = field(default_factory=list)
    license: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def _parse_markdown(path: Path) -> tuple[dict[str, Any], str]:
        source = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        lines = source.splitlines(keepends=True)
        if not lines or lines[0].strip() != "---":
            raise ValueError(f"{path} 缺少标准 YAML frontmatter")

        end = next(
            (
                index
                for index, line in enumerate(lines[1:], start=1)
                if line.strip() == "---"
            ),
            None,
        )
        if end is None:
            raise ValueError(f"{path} 的 YAML frontmatter 未闭合")

        frontmatter = yaml.safe_load("".join(lines[1:end]))
        if not isinstance(frontmatter, dict):
            raise TypeError(f"{path} frontmatter 必须是对象")
        prompt = "".join(lines[end + 1:]).strip()
        if not prompt:
            raise ValueError(f"{path} 缺少 Skill 执行说明")
        return frontmatter, prompt

    @staticmethod
    def _string_list(
            value: Any,
            field_name: str,
            split_whitespace: bool = False,
    ) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            pattern = r"[\s,]+" if split_whitespace else r"\s*,\s*"
            values = re.split(pattern, value.strip()) if value.strip() else []
        elif isinstance(value, (list, tuple, set)):
            values = value
        else:
            raise TypeError(f"{field_name} 必须是字符串或字符串列表")

        result = []
        for item in values:
            if not isinstance(item, str):
                raise TypeError(f"{field_name} 只能包含字符串")
            item = item.strip()
            if item and item not in result:
                result.append(item)
        return result

    @staticmethod
    def _mapping(
            value: Any,
            field_name: str,
    ) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise TypeError(f"{field_name} 必须是对象")
        return value

    @classmethod
    def _mcp_connections(
            cls,
            agents: dict[str, Any],
            path: Path,
    ) -> dict[str, dict[str, Any]]:
        dependencies = cls._mapping(
            agents.get("dependencies"),
            f"{path}: dependencies",
        )
        tools = dependencies.get("tools") or []
        if not isinstance(tools, list):
            raise TypeError(f"{path}: dependencies.tools 必须是列表")

        connections: dict[str, dict[str, Any]] = {}
        for index, dependency in enumerate(tools):
            if not isinstance(dependency, dict):
                raise TypeError(
                    f"{path}: dependencies.tools[{index}] 必须是对象"
                )
            if dependency.get("type") != "mcp":
                continue
            name = str(dependency.get("value") or "").strip()
            if not name:
                raise ValueError(
                    f"{path}: dependencies.tools[{index}].value 不能为空"
                )

            connection = {
                key: dependency[key]
                for key in (
                    "transport",
                    "url",
                    "command",
                    "args",
                    "env",
                    "headers",
                    "forward_auth",
                )
                if dependency.get(key) is not None
            }
            if "transport" in connection:
                connection["transport"] = str(
                    connection["transport"]
                ).replace("-", "_")
            elif connection.get("url"):
                connection["transport"] = "streamable_http"
            elif connection.get("command"):
                connection["transport"] = "stdio"

            # 只声明名称时由宿主环境注入，本地不创建连接。
            if not connection:
                continue
            if name in connections:
                raise ValueError(f"{path}: MCP 依赖名称重复: {name}")
            connections[name] = connection
        return connections

    @classmethod
    def load(
            cls,
            folder: str | Path,
    ) -> "Skill":
        folder = Path(folder)
        skill_path = folder / "SKILL.md"
        frontmatter, prompt = cls._parse_markdown(skill_path)

        name_value = frontmatter.get("name")
        description_value = frontmatter.get("description")
        if not isinstance(name_value, str) or not name_value.strip():
            raise ValueError(f"{skill_path} 必须包含字符串类型的 name")
        if not isinstance(description_value, str) or not description_value.strip():
            raise ValueError(f"{skill_path} 必须包含字符串类型的 description")
        name = name_value.strip()
        description = description_value.strip()
        if len(name) > 64 or not cls.NAME_PATTERN.fullmatch(name):
            raise ValueError(
                f"{skill_path} 的 name 必须是不超过 64 字符的连字符命名"
            )
        if len(description) > 1024:
            raise ValueError(f"{skill_path} 的 description 不能超过 1024 字符")
        if folder.name != name:
            raise ValueError(
                f"Skill 目录名必须与 name 一致: {folder.name} != {name}"
            )

        metadata = cls._mapping(
            frontmatter.get("metadata"),
            f"{skill_path}: metadata",
        )
        allowed_tools = cls._string_list(
            frontmatter.get("allowed-tools"),
            f"{skill_path}: allowed-tools",
            split_whitespace=True,
        )

        agents_path = folder / "agents" / "openai.yaml"
        agents = {}
        if agents_path.exists():
            agents = yaml.safe_load(
                agents_path.read_text(encoding="utf-8-sig")
            ) or {}
            if not isinstance(agents, dict):
                raise TypeError(f"{agents_path} 的顶层内容必须是对象")
        interface = cls._mapping(
            agents.get("interface"),
            f"{agents_path}: interface",
        )
        policy = cls._mapping(
            agents.get("policy"),
            f"{agents_path}: policy",
        )

        mcp = cls._mcp_connections(agents, agents_path)
        keywords = cls._string_list(
            metadata.get("keywords"),
            f"{skill_path}: metadata.keywords",
        )
        title = str(
            interface.get("display_name")
            or name
        ).strip()

        return cls(
            name=name,
            title=title,
            description=description,
            keywords=keywords,
            folder=folder,
            prompt=prompt,
            mcp=mcp,
            frontmatter=frontmatter,
            agents=agents,
            interface=interface,
            policy=policy,
            allowed_tools=allowed_tools,
            license=str(frontmatter.get("license") or "").strip(),
            metadata=metadata,
        )

    @property
    def default_prompt(self) -> str:
        return str(self.interface.get("default_prompt") or "").strip()

    def render_prompt(
            self,
            **values: Any,
    ) -> str:
        prompt = self.prompt
        for name, value in values.items():
            prompt = prompt.replace(
                "{{" + str(name) + "}}",
                str(value),
            )
        return prompt

    @property
    def allow_implicit_invocation(self) -> bool:
        value = self.policy.get("allow_implicit_invocation", True)
        if not isinstance(value, bool):
            raise TypeError(
                "agents/openai.yaml: policy.allow_implicit_invocation 必须是布尔值"
            )
        return value

    @property
    def scripts_dir(self) -> Path:
        return self.folder / "scripts"

    @property
    def references_dir(self) -> Path:
        return self.folder / "references"

    @property
    def assets_dir(self) -> Path:
        return self.folder / "assets"

    def resource_files(self, kind: str) -> list[Path]:
        root = self._resource_dir(kind)
        if not root.exists():
            return []
        return sorted(path for path in root.rglob("*") if path.is_file())

    def resolve_resource(
            self,
            kind: str,
            relative_path: str | Path,
            must_exist: bool = True,
    ) -> Path:
        root = self._resource_dir(kind).resolve()
        target = (root / relative_path).resolve()
        try:
            target.relative_to(root)
        except ValueError as ex:
            raise ValueError("Skill 资源路径不能越出资源目录") from ex
        if must_exist and not target.exists():
            raise FileNotFoundError(target)
        return target

    def allows_tool(self, name: str) -> bool:
        if not self.allowed_tools:
            return True
        return any(fnmatchcase(name, pattern) for pattern in self.allowed_tools)

    def mcp_connections(
            self,
            authorization: str = "",
    ) -> dict[str, dict[str, Any]]:
        connections = {}
        for name, source in self.mcp.items():
            connection = dict(source)
            forward_auth = connection.pop("forward_auth", False)
            if forward_auth and authorization:
                headers = dict(connection.get("headers") or {})
                headers["Authorization"] = authorization
                connection["headers"] = headers
            connections[name] = connection
        return connections

    def _resource_dir(self, kind: str) -> Path:
        if kind not in self.RESOURCE_DIRS:
            raise ValueError(
                f"未知 Skill 资源类型: {kind}; "
                f"可选值为 {', '.join(self.RESOURCE_DIRS)}"
            )
        return self.folder / kind
