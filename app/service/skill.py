"""Skill 服务。"""

import asyncio
import logging
from dataclasses import replace
from pathlib import Path
import time

from app import shared
from app.shared.skill import SkillAgent, SkillManager
from app.state import State


logger = logging.getLogger(__name__)


class GetSkillAgent:

    SCORE = "0.7"

    def __init__(
            self,
            state: State,
            manager: SkillManager,
            agents: dict[tuple[str, str], SkillAgent],
    ):
        self.state = state
        self.manager = manager
        self.agents = agents

    def vector_collection(
            self,
            required: bool = False,
    ) -> str:
        collections = [
            item.name
            for item in self.state.config.vector.collection
            if str(item.type or "").strip().lower() == "kb"
        ]
        if len(collections) == 1:
            return collections[0]
        if required:
            raise ValueError(
                "知识库问答需要且只能配置一个 type 为 kb 的 vector collection"
            )
        return ""

    def __call__(
            self,
            skill: str,
            model: str = "llm",
    ) -> SkillAgent:
        skill_ = self.manager.get(skill)
        skill_ = replace(
            skill_,
            prompt=skill_.render_prompt(
                score=self.SCORE,
                vector_collection=self.vector_collection(
                    required=skill_.name == "kb-qa",
                ),
            ),
        )
        llm: shared.model.LLM | None = self.state.lm.get(model)
        if llm is None:
            raise KeyError(f"模型不存在: {model}")
        model_config = self.state.config.lm.get(model)
        family = str(getattr(model_config, "family", "qwen") or "qwen").strip().lower()
        key = (skill_.name, model)
        if key not in self.agents:
            self.agents[key] = SkillAgent(
                skill=skill_,
                llm=llm,
                family=family,
            )
        return self.agents[key]


class ChatSkill:

    def __init__(
            self,
            get_agent: GetSkillAgent,
    ):
        self.get_agent = get_agent

    async def __call__(
            self,
            skill: str,
            content: str,
            authorization: str = "",
            model: str = "llm",
            max_tokens: int = 0,
            recursion_limit: int = 25,
            thinking: bool = True,
    ):
        try:
            agent = self.get_agent(
                skill=skill,
                model=model,
            )
            async for message in agent.chat(
                    messages={
                        "role": "user",
                        "content": content,
                    },
                    authorization=authorization,
                    max_tokens=max_tokens,
                    recursion_limit=recursion_limit,
                    thinking=thinking,
            ):
                yield message
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            logger.exception(
                "Skill 执行失败: skill=%s model=%s",
                skill,
                model,
            )
            error = str(ex)
            yield shared.skill.build_message(
                data={
                    "id": str(int(time.time() * 1000)),
                    "role": "assistant",
                    "content": f"发生错误：{error}",
                },
                thinking=False,
                status="error",
                error=error,
            )


class SkillService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.manager: SkillManager | None = None
        self.agents: dict[tuple[str, str], SkillAgent] = {}
        self.get_agent: GetSkillAgent | None = None
        self.chat: ChatSkill | None = None
        if state is not None:
            self.init(state=state)

    def resolve_root(self) -> Path:
        root = ""
        if self.state is not None and self.state.config is not None:
            root = self.state.config.root.path or ""
        return Path(
            root or ".",
            "public",
            "skills",
        )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.manager = SkillManager(
            root=self.resolve_root(),
        )
        self.manager.load_all()
        self.agents = {}
        self.get_agent = GetSkillAgent(
            state=self.state,
            manager=self.manager,
            agents=self.agents,
        )
        self.chat = ChatSkill(
            get_agent=self.get_agent,
        )


skill = SkillService()


__all__ = (
    "ChatSkill",
    "GetSkillAgent",
    "SkillService",
    "skill",
)
