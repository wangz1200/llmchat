"""知识问答：wiki 翻页召回 + 子块检索 + 父块排序 + 一次性作答。

结构：
- 状态用 KbState（TypedDict），流程用 LangGraph StateGraph 表达；
- 提示词作为类属性，节点方法通过 partial 注入参数；
- 资料用 <files>/<file>/<chunk> XML 传递，文件内按 chunk_id 排序；
- 引用资料由模型在回答末尾输出，文件名从资料属性中原样复制。

检索只用原始问题做向量查询，不做改写、关键词匹配或正则取词。

用法：
python -m app.service.chat.helper --config config/config.gx.dev.yaml \
    --model deepseek-flash --vector kb "食堂用的碗筷桌布应列支什么费用科目？"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from functools import partial
from pathlib import Path
from typing import Any, TypedDict
from xml.etree.ElementTree import Element, SubElement, fromstring, tostring


from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.config import get_stream_writer
from langgraph.graph import START, StateGraph

from app.service.file.base import QueryFileChunkFromDao, QueryFileFromDao
from app.state import Config, State
from app.store import FileChunkTable, FileTable
from .base import ChatStore


class KbState(TypedDict, total=False):
    question: str
    query: str
    material_text: str
    material_files: list[str]
    findings: list[dict[str, Any]]
    answer: str


class KbGraph:

    NODE_LABELS = {
        "pages": ("query", "查询知识库"),
        "answer": ("answer", "生成回答"),
    }

    WINDOW_PROMPT = """你是资料审阅员。下面是若干文件的原文片段。
只针对用户问题，提取能直接回答问题的内容。
只输出 JSON 对象：
{"findings":[{"scenario":"适用场景/条件","conclusion":"结论（科目/金额/比例/流程/要求）","basis":"文件名","quote":"原文关键句，不超过80字"}]}
要求：
1. 没有相关内容输出 {"findings":[]}；
2. 不合并、不推断、不使用资料外的知识；
3. 保留限定词（不得、除外、仅限、超过、以下等）和数值；
4. basis 必须逐字复制给出的文件名（含开头的编号和结尾的章节后缀），不得缩写、改写或加书名号。
"""

    MERGE_PROMPT = """你是资料汇总员。下面是分段提取结果（可能重复、互补或冲突）。
请合并去重，按场景整理，只输出 JSON 对象：
{"items":[{"scenario":"适用场景/条件","conclusion":"结论","basis":"文件名","quote":"原文关键句"}]}
要求：
1. 同一场景同一结论只保留一条；
2. 同一场景出现不同结论时，分别保留并在 scenario 中注明区别；
3. quote 保留原提取结果中最能支撑结论的原文句，不要改写；
4. 不新增资料外的内容。
"""

    ANSWER_PROMPT = """你是知识问答助手。下面会给出一段检索到的资料，请只依据资料回答用户问题，不得使用资料之外的知识。

回答要求：
1. 先给结论：用一句话直接回答问题的核心（是什么、能不能、谁来做、怎么做）。
2. 再说明依据：引用资料中的关键内容，保留前提、范围、数值、例外和限制条件；不要大段照抄原文。
3. 需要具体操作的，按步骤或要点写清楚；资料没有的内容不要补充。
4. 最后说明适用条件、例外，或资料未覆盖的地方。
5. 用书面、简洁、专业的中文表达，不写“根据资料显示”“综上所述”等套话，不重复题目，全文 400–800 字。

引用要求（必须遵守）：
- 正文中不出现文件名；
- 只要回答依据了资料内容，结尾就必须另起一行输出“## 引用资料”，逐条列出实际依据的文件，格式为：
  1. 《文件名》
- 文件名必须从资料中 `<file name="...">` 的属性里原样复制（含开头的编号和结尾的章节后缀），不得改写、缩写或编造；
- 只列实际用到的文件，至少 1 个，最多 6 个；
- 只有资料完全没有可用内容时才省略这一节，此时正文直接说明资料中没有相关信息。
"""

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        if self.state.dao.table.get(FileChunkTable.TABLE_NAME) is None:
            FileChunkTable(state=self.state).create_table()
        self.query_file_from_dao = QueryFileFromDao(
            state=self.state,
        )
        self.query_chunk_from_dao = QueryFileChunkFromDao(
            state=self.state,
        )
        self.store = ChatStore(state=self.state)

    @staticmethod
    def _parse_json(
        text: str,
    ) -> dict[str, Any]:
        text = str(text or "").strip()
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return {}
        try:
            value = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    def _embed_query(
            self,
            text: str,
    ) -> list[float]:
        last = None
        for attempt in range(3):
            try:
                response = self.state.embedder.embed(
                    text=text,
                )
                data = (
                    response.get("data")
                    if isinstance(response, dict)
                    else None
                )
                if not isinstance(data, list) or not data:
                    raise ValueError("Embedding 服务返回结果为空")
                item = data[0]
                embedding = (
                    item.get("embedding")
                    if isinstance(item, dict)
                    else item
                )
                if not isinstance(embedding, list) or not embedding:
                    raise ValueError("Embedding 响应格式错误")
                return embedding
            except Exception as ex:
                last = ex
                if attempt < 2:
                    time.sleep(1 + attempt)
        raise last

    def _file_names(
            self,
            file_ids: list[str],
    ) -> dict[str, str]:
        ids = sorted({
            int(file_id)
            for file_id in file_ids
            if str(file_id).isdigit()
        })
        if not ids:
            return {}
        try:
            if self.state.dao.table.get(FileTable.TABLE_NAME) is None:
                FileTable(state=self.state).create_table()
            rows = self.query_file_from_dao(
                file_id=ids,
            )
        except Exception as ex:
            print(f"[warn] resolve file name failed: {ex}", file=sys.stderr)
            return {}
        return {
            str(row.get("file_id") or ""): str(row.get("file_name") or "").strip()
            for row in rows
        }

    def _llm_json(
            self,
            system: str,
            user: str,
            model: str,
    ) -> dict[str, Any]:
        result = self.state.lm[model].extract_structured(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            thinking=False,
        )
        return result if isinstance(result, dict) else {}

    def _search_wiki(
            self,
            embedding: list[float],
            vector: str,
            wiki_score: float,
            limit: int,
            offset: int = 0,
    ) -> list[dict[str, Any]]:
        return self.state.vector.search(
            emb=embedding,
            collection=vector,
            fields=["file_id", "text"],
            filter_='type == "file.wiki"',
            limit=limit,
            score=wiki_score,
            offset=offset,
        )

    def _search_chunks(
            self,
            embedding: list[float],
            file_id: str,
            vector: str,
            chunk_score: float,
    ) -> list[dict[str, Any]]:
        fields = ["id", "pid", "type", "file_id", "text"]
        filter_ = (
            'type in ["file.text", "file.image", "file.table"] '
            f"and file_id in [{file_id}]"
        )
        rows = self.state.vector.search(
            emb=embedding,
            collection=vector,
            fields=fields,
            filter_=filter_,
            limit=16384,
            score=chunk_score,
            offset=0,
        )
        return [
            {
                "chunk_id": str(row.get("id") or ""),
                "pid": str(row.get("pid") or "0"),
                "file_id": str(row.get("file_id") or ""),
                "type": str(row.get("type") or ""),
                "text": str(row.get("text") or "").strip(),
                "distance": float(row.get("distance") or 0),
            }
            for row in rows
            if str(row.get("text") or "").strip()
        ]

    def _parent_chunks(
            self,
            chunk_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        ids = sorted({
            int(value)
            for value in chunk_ids
            if str(value).isdigit()
        })
        if not ids:
            return {}
        try:
            rows = self.query_chunk_from_dao(chunk_id=ids)
        except Exception as ex:
            print(f"[warn] query parent chunk failed: {ex}", file=sys.stderr)
            return {}
        return {
            str(row.get("chunk_id") or ""): row
            for row in rows
        }

    async def _pages(
            self,
            state: KbState,
            vector: str,
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
            page_size: int = 20,
            max_pages: int = 20,
            page_keep: int = 12,
            material_chars: int = 30000,
    ) -> dict[str, Any]:
        query = str(state.get("query") or state["question"]).strip()
        embedding = await asyncio.to_thread(
            self._embed_query,
            query,
        )
        parents: dict[str, dict[str, Any]] = {}
        file_order: list[str] = []
        names: dict[str, str] = {}
        for index in range(max_pages):
            page = await asyncio.to_thread(
                self._search_wiki,
                embedding,
                vector,
                wiki_score,
                page_size,
                index * page_size,
            )
            if not page:
                break
            file_ids = []
            for row in page:
                file_id = str(row.get("file_id") or "").strip()
                if not file_id or file_id == "0" or file_id in file_ids:
                    continue
                file_ids.append(file_id)
                if file_id not in file_order:
                    file_order.append(file_id)
            names.update(
                await asyncio.to_thread(self._file_names, file_ids)
            )
            results = await asyncio.gather(
                *[
                    asyncio.to_thread(
                        self._search_chunks,
                        embedding,
                        file_id,
                        vector,
                        chunk_score,
                    )
                    for file_id in file_ids
                ],
                return_exceptions=True,
            )
            hits = []
            for result in results:
                if isinstance(result, Exception):
                    continue
                hits.extend(result)
            if not hits:
                if len(page) < page_size:
                    break
                continue
            chunk_ids = [
                item["pid"] if item["pid"] != "0" else item["chunk_id"]
                for item in hits
            ]
            rows = await asyncio.to_thread(self._parent_chunks, chunk_ids)
            local: dict[str, dict[str, Any]] = {}
            for item in hits:
                chunk_id = (
                    item["pid"] if item["pid"] != "0" else item["chunk_id"]
                )
                row = rows.get(chunk_id)
                if row is None or chunk_id in local:
                    continue
                text = str(row.get("text") or "").strip()
                if not text:
                    continue
                local[chunk_id] = {
                    "chunk_id": chunk_id,
                    "file_id": str(row.get("file_id") or ""),
                    "text": text,
                    "distance": float(item["distance"]),
                }
            if not local:
                if len(page) < page_size:
                    break
                continue
            items = sorted(
                local.values(),
                key=lambda item: -item["distance"],
            )[:page_keep]
            for item in items:
                if item["chunk_id"] in parents:
                    continue
                parents[item["chunk_id"]] = {
                    "chunk_id": item["chunk_id"],
                    "file_id": item["file_id"],
                    "text": item["text"],
                    "distance": item["distance"],
                }
            if len(page) < page_size:
                break
        root = Element("files")
        used = 0
        for file_id in file_order:
            chunks = [
                item for item in parents.values()
                if item["file_id"] == file_id
            ]
            if not chunks:
                continue
            node = SubElement(
                root,
                "file",
                {"id": file_id, "name": names.get(file_id) or file_id},
            )
            for item in sorted(
                    chunks,
                    key=lambda value: (
                        int(value["chunk_id"])
                        if str(value["chunk_id"]).isdigit()
                        else 0
                    ),
            ):
                if used + len(item["text"]) > material_chars:
                    break
                child = SubElement(node, "chunk", {"id": item["chunk_id"]})
                child.text = item["text"]
                used += len(item["text"])
            if not len(node):
                root.remove(node)
        return {
            "query": query,
            "material_text": tostring(root, encoding="unicode"),
            "material_files": [
                node.get("name") or ""
                for node in root.findall("file")
                if node.get("name")
            ],
        }

    async def _answer(
            self,
            state: KbState,
            model: str = "default",
            thinking: bool = False,
    ) -> dict[str, Any]:
        llm = self.state.lm[model]
        config = self.state.config.lm[model] if self.state.config else None
        family = str(
            getattr(config, "family", "qwen") or "qwen"
        ).strip().lower()
        model_obj = getattr(llm, f"to_{family}")(
            thinking=thinking,
            temperature=0,
        )
        writer = get_stream_writer()
        answer_parts = []
        async for chunk in model_obj.astream([
                SystemMessage(content=self.ANSWER_PROMPT),
                HumanMessage(content=(
                    f"用户问题：{state['question']}\n\n"
                    f"{state.get('material_text', '')}"
                )),
        ]):
            additional = getattr(chunk, "additional_kwargs", None) or {}
            reasoning = str(
                additional.get("reasoning_content")
                or additional.get("reasoning")
                or ""
            )
            if reasoning:
                writer({"content": reasoning, "thinking": True})
            content = chunk.content
            if isinstance(content, list):
                content = "".join(
                    str(part.get("text") or "") if isinstance(part, dict) else str(part)
                    for part in content
                )
            content = str(content or "")
            if content:
                writer({"content": content, "thinking": False})
                answer_parts.append(content)
        body = "".join(answer_parts).strip()
        return {"answer": body}

    def _build_graph(
            self,
            model: str,
            vector: str,
            wiki_score: float,
            chunk_score: float,
            thinking: bool = False,
    ):
        graph = StateGraph(KbState)
        graph.add_node(
            "pages",
            partial(
                self._pages,
                vector=vector,
                wiki_score=wiki_score,
                chunk_score=chunk_score,
            ),
        )
        graph.add_node(
            "answer",
            partial(self._answer, model=model, thinking=thinking),
        )
        graph.add_edge(START, "pages")
        graph.add_edge("pages", "answer")
        return graph.compile()

    async def run(
            self,
            query: str = "",
            model: str = "default",
            vector: str = "default",
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
            thinking: bool = False,
    ):
        graph = self._build_graph(
            model=model,
            vector=vector,
            wiki_score=wiki_score,
            chunk_score=chunk_score,
            thinking=thinking,
        )
        async for mode, event in graph.astream(
                {"question": query},
                stream_mode=["updates", "custom"],
        ):
            yield {"answer_token": event} if mode == "custom" else event

    async def stream(
            self,
            query: str = "",
            model: str = "default",
            vector: str = "default",
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
            thinking: bool = False,
    ):
        graph = self._build_graph(
            model=model,
            vector=vector,
            wiki_score=wiki_score,
            chunk_score=chunk_score,
            thinking=thinking,
        )
        async for mode, event in graph.astream(
                {"question": query},
                stream_mode=["updates", "custom"],
        ):
            if mode == "custom":
                payload = event or {}
                content = str(payload.get("content") or "")
                if content:
                    yield {
                        "type": "content",
                        "content": content,
                        "thinking": bool(payload.get("thinking")),
                    }
                continue
            node, values = next(iter(event.items()))
            yield {"type": "node", "node": node, "values": values or {}}

    @staticmethod
    def _message(
            data: dict[str, Any],
            **extra: Any,
    ) -> str:
        return json.dumps({**data, **extra}, ensure_ascii=False)

    def resolve_vector(self) -> str:
        names = [
            item.name
            for item in self.state.config.vector.collection
            if str(item.type or "").strip().lower() == "kb"
        ]
        if len(names) != 1:
            raise ValueError(
                "知识库问答需要且只能配置一个 type 为 kb 的 vector collection"
            )
        return names[0]

    async def chat(
            self,
            content: str,
            session_id: str | int = 0,
            user_id: str | int = 0,
            llm: str = "llm",
            score: float = 0.3,
            thinking: bool = False,
            extra: dict | None = None,
            vector: str = "",
    ):
        content = str(content or "").strip()
        if not content:
            raise ValueError("内容不能为空")
        if not vector:
            vector = self.resolve_vector()
        order = int(time.time() * 1000)
        self.store.add_chat_log_to_dao(
            data={
                "session_id": session_id,
                "role": "user",
                "content": content,
                "extra": extra or {},
                "order": order,
                "created_by": user_id,
            },
        )
        parts: list[str] = []
        files: list[str] = []
        nodes: list[str] = []
        finished = False
        yield self._message(
            {
                "id": "",
                "role": "tool",
                "content": "正在查询知识库...",
                "name": "query",
                "tool_call_id": "query",
            },
            status="running",
        )
        try:
            async for event in self.stream(
                    query=content,
                    model=llm,
                    vector=vector,
                    wiki_score=score,
                    thinking=thinking,
            ):
                if event.get("type") == "content":
                    text = str(event.get("content") or "")
                    if not text:
                        continue
                    is_thinking = bool(event.get("thinking"))
                    if not is_thinking:
                        parts.append(text)
                    yield self._message(
                        {
                            "id": "",
                            "role": "assistant",
                            "content": text,
                        },
                        thinking=is_thinking,
                    )
                    continue
                node = str(event.get("node") or "")
                values = event.get("values") or {}
                name, label = self.NODE_LABELS.get(node, (node, node))
                if name and name not in nodes:
                    nodes.append(name)
                if node == "pages":
                    files = [
                        str(item)
                        for item in values.get("material_files", [])
                        if str(item).strip()
                    ]
                    yield self._message(
                        {
                            "id": "",
                            "role": "tool",
                            "content": f"{label}完成：命中 {len(files)} 个文件",
                            "name": name,
                            "tool_call_id": "query",
                        },
                        status="finished",
                    )
                    if files:
                        yield self._message(
                            {
                                "id": "",
                                "role": "reference",
                                "content": "\n".join(files),
                                "name": name,
                                "tool_call_id": "query",
                            },
                            status="finished",
                        )
                    yield self._message(
                        {
                            "id": "",
                            "role": "tool",
                            "content": "正在生成回答...",
                            "name": "answer",
                            "tool_call_id": "answer",
                        },
                        status="running",
                    )
                elif node == "answer":
                    if "answer" not in nodes:
                        nodes.append("answer")
                    yield self._message(
                        {
                            "id": "",
                            "role": "tool",
                            "content": f"{label}完成",
                            "name": name,
                            "tool_call_id": "answer",
                        },
                        status="finished",
                    )
            finished = True
        finally:
            self.store.add_chat_log_to_dao(
                data={
                    "session_id": session_id,
                    "role": "assistant",
                    "content": "".join(parts),
                    "extra": {
                        "tools": {
                            "calls": [
                                {"name": name, "status": "finished"}
                                for name in nodes
                            ],
                        },
                        "references": files,
                        "engine": "kb_graph",
                        "status": "finished" if finished else "cancelled",
                    },
                    "order": order + 1,
                    "created_by": user_id,
                },
            )
        yield self._message(
            {
                "id": "",
                "role": "assistant",
                "content": "",
            },
            thinking=False,
            status="finished",
        )



async def main(
        args: argparse.Namespace,
    ) -> None:
    config = Config.load_from_yaml(args.config)
    app_state = State()
    app_state.init_from_config(config)
    collection = args.vector or next(
        item.name
        for item in config.vector.collection
        if str(item.type or "").lower() == "kb"
    )
    graph = KbGraph(state=app_state)
    answer_started = False
    async for event in graph.run(
            query=args.question,
            model=args.model,
            vector=collection,
            wiki_score=args.wiki_score,
            chunk_score=args.chunk_score,
            thinking=args.thinking,
    ):
        node, values = next(iter(event.items()))
        values = values or {}
        if node == "answer_token":
            sys.stdout.write(values.get("content", ""))
            sys.stdout.flush()
            answer_started = True
        elif node == "answer":
            continue
        elif args.verbose:
            print(
                f"[{node}] "
                + json.dumps(
                    _compact(values),
                    ensure_ascii=False,
                    default=str,
                ),
                flush=True,
            )
    if answer_started:
        print()


def _compact(
        value,
        limit: int = 1500,
        items: int = 40,
):
    if isinstance(value, str):
        if len(value) > limit:
            return value[:limit] + f"...<{len(value)} chars>"
        return value
    if isinstance(value, list):
        result = [
            _compact(item, limit=limit, items=items)
            for item in value[:items]
        ]
        if len(value) > items:
            result.append(f"...<{len(value)} items>")
        return result
    if isinstance(value, dict):
        return {
            key: _compact(item, limit=limit, items=items)
            for key, item in value.items()
        }
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LangGraph 知识问答")
    parser.add_argument("question")
    parser.add_argument("--config", default="config/config.gx.dev.yaml")
    parser.add_argument("--model", default="qwen3_5-122b-a10b-ali")
    parser.add_argument("--vector", default="kb")
    parser.add_argument("--wiki-score", type=float, default=0.3)
    parser.add_argument("--chunk-score", type=float, default=0.4)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(main(parse_args()))



