from __future__ import annotations

import asyncio
from contextlib import aclosing
import datetime
import time

from langchain.agents import create_agent
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_mcp_adapters.client import MultiServerMCPClient

from app import shared
from .base import Skill
from .util import build_message


class SkillAgent:
    PROMPT_TEMPLATE = """你是一名业务助手技能专家。你必须严格按照当前 Skill 的规则完成任务。

# 当前时间
{datetime}

# Skill 信息
名称：{title}
说明：{description}

# Skill 规则
{skill}

# 工具错误处理
工具调用失败时，必须阅读工具返回的错误信息，修正调用参数或 SQL 后重新调用工具。不得因一次可纠正的工具错误直接终止任务。
"""

    @classmethod
    def load(
            cls,
            folder_path: str,
            llm: shared.model.LLM,
    ) -> "SkillAgent":
        return cls(
            skill=Skill.load(folder_path),
            llm=llm,
        )

    def __init__(
            self,
            skill: Skill,
            llm: shared.model.LLM,
            family: str = "qwen",
    ):
        self.skill = skill
        self.llm = llm
        self.family = str(family or "qwen").strip().lower()
        self.tools = None
        self._tools_lock = asyncio.Lock()

    def build_prompt(self) -> str:
        return self.PROMPT_TEMPLATE.format(
            datetime=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            title=self.skill.title,
            description=self.skill.description,
            skill=self.skill.render_prompt(score="0.7"),
        )

    async def get_tools(
            self,
            authorization: str = "",
    ) -> list:
        if not self.skill.mcp:
            return []
        if self.tools is not None and not authorization:
            return self.tools
        async with self._tools_lock:
            if self.tools is None or authorization:
                client = MultiServerMCPClient(
                    connections=self.skill.mcp_connections(
                        authorization=authorization,
                    ),
                    tool_name_prefix=False,
                )
                tools = await client.get_tools()
                tools = [
                    tool
                    for tool in tools
                    if self.skill.allows_tool(str(getattr(tool, "name", "")))
                ]
                for tool in tools:
                    tool.handle_tool_error = True
                if not authorization:
                    self.tools = tools
                return tools
        return self.tools or []

    async def create_agent(
            self,
            authorization: str = "",
            max_tokens: int = 0,
            thinking: bool = True,
    ):
        to_model = getattr(self.llm, f"to_{self.family}", None)
        if not callable(to_model):
            raise ValueError(f"模型 family 不支持: {self.family}")
        model = to_model(
            max_tokens=max_tokens,
            thinking=thinking,
        )
        tools = await self.get_tools(authorization=authorization)
        return create_agent(
            model=model,
            tools=tools,
            system_prompt=self.build_prompt(),
        )

    @staticmethod
    def normalize_messages(
            messages: dict | list[dict],
    ) -> list[dict]:
        if isinstance(messages, dict):
            return [messages]
        return messages

    async def invoke(
            self,
            messages: dict | list[dict],
            authorization: str = "",
            max_tokens: int = 0,
            recursion_limit: int = 25,
            thinking: bool = True,
    ):
        agent = await self.create_agent(
            authorization=authorization,
            max_tokens=max_tokens,
            thinking=thinking,
        )
        return await agent.ainvoke(
            input={
                "messages": self.normalize_messages(messages),
            },
            config=RunnableConfig(
                recursion_limit=recursion_limit,
            ),
        )

    async def chat(
            self,
            messages: dict | list[dict],
            authorization: str = "",
            max_tokens: int = 0,
            recursion_limit: int = 25,
            thinking: bool = True,
    ):
        agent = await self.create_agent(
            authorization=authorization,
            max_tokens=max_tokens,
            thinking=thinking,
        )
        stream = agent.astream(
            input={
                "messages": self.normalize_messages(messages),
            },
            stream_mode=["messages"],
            config=RunnableConfig(
                recursion_limit=recursion_limit,
            ),
        )
        async with aclosing(stream) as chunks:
            order = int(time.time() * 1000)
            async for mode, event in chunks:
                if mode != "messages":
                    continue
                order += 1
                msg = event[0]
                msg_id = getattr(msg, "id", "") or str(order)
                if isinstance(msg, ToolMessage):
                    yield build_message(
                        {
                            "id": msg_id,
                            "role": "tool",
                            "content": f"调用工具[{msg.name or ''}]结束",
                        },
                        status="finished",
                        name=msg.name or "",
                        tool_call_id=msg.tool_call_id or "",
                    )
                    continue

                reasoning = getattr(msg, "additional_kwargs", {}).get(
                    "reasoning_content",
                    "",
                )
                content = reasoning or getattr(msg, "content", "")
                if content:
                    yield build_message(
                        {
                            "id": msg_id,
                            "role": "assistant",
                            "content": str(content),
                        },
                        thinking=bool(reasoning),
                    )

                for tool_call in getattr(msg, "tool_calls", None) or []:
                    yield build_message(
                        {
                            "id": msg_id,
                            "role": "tool",
                            "content": f"正在调用工具[{tool_call.get('name', '')}]...",
                        },
                        status="running",
                        name=tool_call.get("name", ""),
                        tool_call_id=tool_call.get("id", ""),
                    )
        yield build_message(
            {
                "id": str(order + 1),
                "role": "assistant",
                "content": "",
            },
            thinking=False,
            status="finished",
        )
