"""报告生成图（不依赖 MCP）。

流程：
START → plan → background → data → research → write → review → assemble

内置工具：
- 模板读取（io_read）：template_path → 文本；
- 知识库检索（vector_file_wiki_search / vector_search）：复用 KbGraph 的 wiki 翻页 + 子块检索 + 父块展开；
- 数据库只读查询（dao_table_list / dao_sql_execute）：information_schema 列表 + 单条 SELECT。
"""

from __future__ import annotations

import asyncio
import json
import re
from functools import partial
from pathlib import Path
from typing import Any, TypedDict
from xml.etree.ElementTree import fromstring

import sqlalchemy as sa
from langgraph.graph import START, StateGraph

from app.service.chat.helper import KbGraph
from app.state import State


class ReportState(TypedDict, total=False):
    topic: str
    requirements: str
    template: str
    template_path: str
    outline: list[dict[str, Any]]
    template_sections: list[str]
    background: dict[str, Any]
    data: str
    sections: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    review: dict[str, Any]
    markdown: str
    tools: list[str]


class ReportGraph:

    PLAN_PROMPT = """你是报告策划。根据报告主题、章节骨架和内容要求，为每一章补充写作要点与检索词。

只输出 JSON 对象：
{"outline":[{"title":"章节标题","points":["本章要写什么"],"queries":["检索短语"]}]}

要求：
1. 给了章节骨架的，标题必须与骨架完全一致、顺序不变；没给骨架的，按“背景—现状—问题—对策—结论”设计 4-8 章；
2. points 每章 3-5 条，具体到要回答的问题；
3. queries 每章 1-3 条短语，用于到知识库检索；
4. 内容要求中的“必须包含/重点分析”等，要分配到对应章节的 points；
5. 字符串内不要使用英文双引号，统一用中文引号。
"""

    BACKGROUND_PROMPT = """你是资料分析员。下面是围绕报告主题检索到的资料片段。
请提炼报告所需的背景信息，只输出 JSON 对象：
{"facts":["事实"],"definitions":["口径或定义"],"data":["关键数据"],"gaps":["资料缺口"]}

要求：
1. 只写资料中确实存在的内容，不推测；
2. 每条不超过 80 字，facts/data 尽量带年份、数值、单位；
3. gaps 写资料没有覆盖、但报告需要的信息；
4. 字符串内不要使用英文双引号。
"""

    DATA_PROMPT = """你是数据分析员。判断报告是否需要数据库统计口径的数据。

可用数据表：
{tables}

只输出 JSON 对象：
{{"sql":"单条只读 SELECT 或 WITH 查询；不需要数据库数据时输出空字符串","reason":"为什么需要或不需要"}}

要求：
1. 只能查询上面列出的表，只能使用 SELECT / WITH，不得修改数据；
2. 需要统计时给出可执行的单条 SQL，字段用英文别名；
3. 报告主题已能从知识库资料获得的数据，不要重复查库；
4. 字符串内不要使用英文双引号。
"""

    CHAPTER_PROMPT = """你是报告撰写人。根据报告主题、内容要求、背景要点、数据库结果和本章资料，撰写本章正文。

要求：
1. 只使用提供的资料与数据，不得编造；
2. 覆盖本章要点，每条要点至少有一处落点；
3. 用 Markdown 写正文，可按需使用小标题、列表、表格；
4. 有表格时，在表格上方单独一行写“表X-X  名称”；有图时，在图下方单独一行写“图X-X  名称”；
5. 篇幅 400-800 字；资料不足时直接写“资料不足：缺什么”；
6. 正文不出现文件名、chunk_id，不写“根据资料显示”这类套话；
7. 不要重复本章标题；
8. 严格遵循“模板本章格式要求”中的标题层级、编号、表格与图表标题写法，冲突时以模板为准。
"""

    REVIEW_PROMPT = """你是审稿人。检查报告草稿是否满足内容要求，并做一致性检查。

只输出 JSON 对象：
{"coverage":[{"requirement":"内容要求中的点","status":"covered或missing","where":"落点章节"}],
 "issues":[{"section":"章节","type":"缺口/重复/矛盾/格式","detail":"具体问题"}]}

要求：
1. coverage 覆盖内容要求中的每一条；
2. issues 只列确实存在的问题，没有就输出空数组；
3. 不改写正文，只指出问题；
4. 字符串内不要使用英文双引号。
"""

    VERIFY_PROMPT = """你是报告审校人。逐章核对草稿与本章资料、模板要求是否一致，找出必须修正的问题。

只输出 JSON 对象：
{"issues":[{"section":"章节标题","type":"格式/事实/缺失","detail":"具体问题","fix":"修改要求"}]}

要求：
1. 对照模板检查每章格式：标题层级、编号、表格与图表标题、必需的小节是否缺失或错位；
2. 反查事实：草稿中的数字、单位、结论是否能在本章资料中找到依据，找不到或与资料矛盾的要指出；
3. 指出章节之间的重复、前后矛盾；
4. 没有问题时输出 {"issues":[]}；
5. 字符串内不要使用英文双引号。
"""

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.kb = KbGraph(state=state)
        self.tools: set[str] = set()
        self.thinking: bool = False

    # ---------------- 基础调用 ----------------

    def _chat(
            self,
            system: str,
            user: str,
            model: str,
    ) -> str:
        kwargs: dict[str, Any] = {}
        try:
            family = str(
                self.state.config.lm[model].family or "qwen"
            ).strip().lower()
        except Exception:
            family = "qwen"
        if family == "qwen":
            kwargs["extra_body"] = {
                "chat_template_kwargs": {
                    "enable_thinking": bool(self.thinking),
                },
            }
        response = self.state.lm[model].chat(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            stream=False,
            temperature=0,
            **kwargs,
        )
        return str(response.choices[0].message.content or "").strip()

    def _json(
            self,
            system: str,
            user: str,
            model: str,
    ) -> dict[str, Any]:
        for attempt in range(2):
            text = self._chat(system, user, model)
            value = self._parse_json(text)
            if value:
                return value
            if attempt == 0:
                user += (
                    "\n\n注意：上一次输出不是合法 JSON，请重新只输出一个 JSON 对象，"
                    "字符串内用中文引号。"
                )
        return {}

    @staticmethod
    def _parse_json(
            text: str,
    ) -> dict[str, Any]:
        match = re.search(r"\{.*\}", text or "", flags=re.S)
        if not match:
            return {}
        try:
            value = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _list(
            value: Any,
    ) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    # ---------------- 内置工具 ----------------

    @staticmethod
    def read_template(
            path: str,
    ) -> str:
        if not path:
            return ""
        file_path = Path(path)
        if not file_path.is_file():
            return ""
        try:
            return file_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def db_tables(self) -> list[str]:
        try:
            with self.state.dao.begin() as tx:
                rows = tx.execute(sa.text(
                    "select table_name from information_schema.tables "
                    "where table_schema = 'public' order by table_name"
                )).fetchall()
            return [str(row[0]) for row in rows]
        except Exception:
            return []

    def db_query(
            self,
            sql: str,
    ) -> str:
        sql = str(sql or "").strip().rstrip(";").strip()
        if not sql or not re.match(r"^(select|with)\b", sql, flags=re.I):
            return ""
        if ";" in sql:
            return ""
        if not re.search(r"\blimit\b", sql, flags=re.I):
            sql = f"{sql} limit 100"
        try:
            with self.state.dao.begin() as tx:
                rows = tx.execute(sa.text(sql)).fetchmany(100)
            data = [
                {key: value for key, value in row._mapping.items()}
                for row in rows
            ]
            return json.dumps(data, ensure_ascii=False, default=str)[:6000]
        except Exception as ex:
            return f"数据库查询失败：{ex}"

    # ---------------- 节点 ----------------

    @staticmethod
    def _template_titles(
            template: str,
    ) -> list[str]:
        titles = []
        inside = False
        in_block = False
        for line in template.splitlines():
            text = line.strip()
            if not inside:
                if text.startswith("#") and "章节结构" in text:
                    inside = True
                continue
            if text.startswith("```"):
                if in_block:
                    break
                in_block = True
                continue
            if not in_block:
                continue
            if not text or text.startswith(("封面", "目录", "说明", "注：", "附表")):
                continue
            titles.append(text)
        return titles

    @staticmethod
    def _template_sections(
            template: str,
    ) -> list[dict[str, str]]:
        """按 Markdown 二级标题切分模板章节，保留每章格式要求。"""
        sections: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for raw in template.splitlines():
            text = raw.strip()
            if text.startswith("## ") and not text.startswith("###"):
                current = {
                    "title": text[3:].strip(),
                    "body": [],
                }
                sections.append(current)
                continue
            if current is not None:
                current["body"].append(raw.rstrip())
        result = []
        for item in sections:
            title = str(item["title"]).strip()
            if not title or any(
                    key in title
                    for key in (
                        "参考资料",
                        "附录",
                        "目录",
                        "封面",
                        "附件",
                        "附表",
                    )
            ):
                continue
            body = "\n".join(item["body"]).strip()
            result.append({
                "title": title,
                "body": body[:4000],
            })
        if result:
            return result
        return [
            {"title": title, "body": ""}
            for title in ReportGraph._template_titles(template)
        ]

    @staticmethod
    def _normalize_title(
            title: str,
    ) -> str:
        match = re.match(
            r"^第\s*([一二三四五六七八九十\d]+)\s*章\s*[：:、.\s]*(.*)$",
            title.strip(),
        )
        if not match:
            return title
        number, rest = match.group(1), match.group(2).strip()
        mapping = {
            "1": "一", "2": "二", "3": "三", "4": "四", "5": "五",
            "6": "六", "7": "七", "8": "八", "9": "九", "10": "十",
        }
        return f"{mapping.get(number, number)}、{rest}" if rest else title

    async def _plan(
            self,
            state: ReportState,
            model: str = "default",
    ) -> dict[str, Any]:
        template = str(state.get("template") or "").strip()
        if not template:
            template = self.read_template(
                str(state.get("template_path") or ""),
            )
        if template:
            self.tools.add("template")
        template_sections = (
            self._template_sections(template) if template else []
        )
        background = json.dumps(
            state.get("background", {}),
            ensure_ascii=False,
        )
        prompt = [
            f"报告主题：{state['topic']}",
            f"内容要求：{state.get('requirements') or '无'}",
            f"已检索到的背景与数据：{background}\n{state.get('data') or ''}",
        ]
        if template_sections:
            prompt.append("模板章节（标题与每章格式必须严格遵守）：")
            for item in template_sections:
                prompt.append(
                    f"【{item['title']}】\n{item['body'] or '（无额外格式说明）'}"
                )
        data = await asyncio.to_thread(
            self._json,
            self.PLAN_PROMPT,
            "\n\n".join(prompt),
            model,
        )
        outline = []
        for item in data.get("outline", []) or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            outline.append({
                "title": self._normalize_title(title),
                "points": self._list(item.get("points")) or [title],
                "queries": self._list(item.get("queries")) or [title],
            })
        if template_sections:
            titles = [item["title"] for item in template_sections]
            if len(outline) != len(titles):
                outline = [
                    {
                        "title": title,
                        "points": [title],
                        "queries": [f"{state['topic']} {title}"],
                    }
                    for title in titles
                ]
            else:
                for item, title in zip(outline, titles):
                    item["title"] = title
            for item, section in zip(outline, template_sections):
                item["template"] = section["body"]
        return {
            "outline": outline,
            "template_sections": [
                item["title"] for item in template_sections
            ],
        }

    async def _material(
            self,
            query: str,
            vector: str,
            wiki_score: float,
            chunk_score: float,
    ) -> str:
        self.tools.add("query")
        try:
            result = await self.kb._pages(
                {"question": query, "query": query},
                vector=vector,
                wiki_score=wiki_score,
                chunk_score=chunk_score,
            )
            return str(result.get("material_text") or "")
        except Exception:
            return ""

    async def _background(
            self,
            state: ReportState,
            model: str = "default",
            vector: str = "kb",
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
    ) -> dict[str, Any]:
        queries = [state["topic"]]
        for part in re.split(
                r"[。；;\n]",
                str(state.get("requirements") or ""),
        ):
            part = part.strip()
            if part:
                queries.append(part)
        template = str(state.get("template") or "").strip()
        if not template:
            template = self.read_template(
                str(state.get("template_path") or ""),
            )
        if template:
            for item in self._template_sections(template)[:4]:
                queries.append(str(item["title"]))
        queries = queries[:6]
        materials = await asyncio.gather(
            *[
                self._material(query, vector, wiki_score, chunk_score)
                for query in queries
                if query.strip()
            ],
        )
        body = "\n\n".join(text for text in materials if text.strip())[:40000]
        data = await asyncio.to_thread(
            self._json,
            self.BACKGROUND_PROMPT,
            (
                f"报告主题：{state['topic']}\n"
                f"内容要求：{state.get('requirements') or '无'}\n\n{body}"
            ),
            model,
        )
        return {
            "background": {
                "facts": self._list(data.get("facts")),
                "definitions": self._list(data.get("definitions")),
                "data": self._list(data.get("data")),
                "gaps": self._list(data.get("gaps")),
            },
        }

    async def _data(
            self,
            state: ReportState,
            model: str = "default",
    ) -> dict[str, Any]:
        tables = self.db_tables()
        if not tables:
            return {"data": ""}
        data = await asyncio.to_thread(
            self._json,
            self.DATA_PROMPT.format(tables="、".join(tables[:60])),
            (
                f"报告主题：{state['topic']}\n"
                f"内容要求：{state.get('requirements') or '无'}"
            ),
            model,
        )
        sql = str(data.get("sql") or "").strip()
        if not sql:
            return {"data": ""}
        self.tools.add("database")
        return {"data": await asyncio.to_thread(self.db_query, sql)}

    async def _research(
            self,
            state: ReportState,
            vector: str = "kb",
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
    ) -> dict[str, Any]:
        sections = await asyncio.gather(
            *[
                self._section_material(
                    state["topic"],
                    item,
                    vector,
                    wiki_score,
                    chunk_score,
                )
                for item in state.get("outline", [])
            ],
        )
        return {"sections": sections}

    async def _section_material(
            self,
            topic: str,
            section: dict[str, Any],
            vector: str,
            wiki_score: float,
            chunk_score: float,
    ) -> dict[str, Any]:
        query = " ".join([
            topic,
            str(section.get("title") or ""),
            " ".join(section.get("points", [])),
            " ".join(section.get("queries", [])),
        ]).strip()
        material = await self._material(query, vector, wiki_score, chunk_score)
        return {
            "title": str(section.get("title") or ""),
            "points": list(section.get("points", [])),
            "material": material,
            "draft": "",
        }

    async def _write(
            self,
            state: ReportState,
            model: str = "default",
    ) -> dict[str, Any]:
        background = json.dumps(state.get("background", {}), ensure_ascii=False)
        data = str(state.get("data") or "")
        sections = []
        previous = ""
        for section in state.get("sections", []):
            section = await self._write_section(
                topic=state["topic"],
                requirements=state.get("requirements") or "",
                background=background,
                data=data,
                section=section,
                model=model,
                previous=previous,
            )
            sections.append(section)
            summary = str(section.get("draft") or "").strip()[:300]
            previous = f"{previous}\n{section['title']}：{summary}".strip()
        return {"sections": sections}

    async def _write_section(
            self,
            topic: str,
            requirements: str,
            background: str,
            data: str,
            section: dict[str, Any],
            model: str,
            previous: str = "",
            issues: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        material = str(section.get("material") or "").strip()
        issues = issues or []
        issue_text = "\n".join(
            f"- [{item.get('type') or '问题'}] {item.get('detail') or ''}"
            f"（修改要求：{item.get('fix') or '按模板与资料修正'}）"
            for item in issues
            if isinstance(item, dict)
        )
        if not material:
            draft = "资料不足：未检索到与该章相关的资料。"
        else:
            prompt = (
                f"报告主题：{topic}\n"
                f"内容要求：{requirements or '无'}\n"
                f"本章标题：{section['title']}\n"
                f"本章要点：{'；'.join(section.get('points', []))}\n"
                f"模板本章格式要求：{section.get('template') or '无'}\n"
                f"上一章内容摘要：{previous or '无'}\n\n"
                f"背景要点：{background}\n"
                f"数据库结果：{data or '无'}\n\n"
                f"需要修正的问题：\n{issue_text or '无'}\n\n"
                f"{material}"
            )
            draft = await asyncio.to_thread(
                self._chat,
                self.CHAPTER_PROMPT,
                prompt,
                model,
            )
        result = dict(section)
        result["draft"] = self._strip_repeat_title(
            draft.strip(),
            str(section.get("title") or ""),
        )
        return result

    @staticmethod
    def _strip_repeat_title(
            text: str,
            title: str,
    ) -> str:
        key = re.sub(r"[：:、\s]", "", title)
        if not key:
            return text
        kept = []
        for line in text.splitlines():
            plain = re.sub(r"[#*\s]", "", line.strip())
            plain = re.sub(r"[：:、]", "", plain)
            if plain and key == plain:
                continue
            kept.append(line)
        return "\n".join(kept).strip() or text

    async def _validate(
            self,
            state: ReportState,
            model: str = "default",
    ) -> dict[str, Any]:
        issues: list[dict[str, Any]] = []
        sections = list(state.get("sections", []))
        titles = [str(item.get("title") or "") for item in sections]
        for title in state.get("template_sections") or []:
            if not any(
                    title == item or title in item or item in title
                    for item in titles
            ):
                issues.append({
                    "section": title,
                    "type": "缺失",
                    "detail": f"缺少模板章节：{title}",
                    "fix": "按模板补写该章节",
                })
        body = []
        for section in sections:
            body.append(
                f"## {section['title']}\n{section.get('draft') or ''}\n\n"
                f"【本章资料】\n{str(section.get('material') or '')[:8000]}"
            )
        text = "\n\n".join(body)[:40000]
        data = await asyncio.to_thread(
            self._json,
            self.VERIFY_PROMPT,
            (
                f"报告主题：{state['topic']}\n"
                f"内容要求：{state.get('requirements') or '无'}\n"
                f"模板章节：{'、'.join(state.get('template_sections') or []) or '无'}\n\n"
                f"{text}"
            ),
            model,
        )
        for item in data.get("issues", []) or []:
            if not isinstance(item, dict):
                continue
            section = str(item.get("section") or "").strip()
            detail = str(item.get("detail") or "").strip()
            if not detail:
                continue
            issues.append({
                "section": section,
                "type": str(item.get("type") or "问题"),
                "detail": detail,
                "fix": str(item.get("fix") or ""),
            })
        return {"issues": issues}

    async def _repair(
            self,
            state: ReportState,
            model: str = "default",
    ) -> dict[str, Any]:
        issues = [
            item
            for item in state.get("issues", [])
            if isinstance(item, dict)
        ]
        if not issues:
            return {}
        background = json.dumps(state.get("background", {}), ensure_ascii=False)
        data = str(state.get("data") or "")
        sections = []
        for section in state.get("sections", []):
            title = str(section.get("title") or "")
            related = [
                item
                for item in issues
                if str(item.get("section") or "")
                and (
                        str(item.get("section")) == title
                        or str(item.get("section")) in title
                        or title in str(item.get("section"))
                )
            ]
            if not related:
                sections.append(section)
                continue
            sections.append(await self._write_section(
                topic=state["topic"],
                requirements=state.get("requirements") or "",
                background=background,
                data=data,
                section=section,
                model=model,
                issues=related,
            ))
        return {"sections": sections}

    @staticmethod
    def _heading_level(
            title: str,
    ) -> int:
        title = title.strip()
        if re.match(r"^[一二三四五六七八九十]+、", title):
            return 2
        if re.match(r"^（[一二三四五六七八九十]+）", title):
            return 3
        if re.match(r"^\d+[、.]", title):
            return 4
        if re.match(r"^（\d+）", title):
            return 5
        return 2

    def _assemble(
            self,
            state: ReportState,
    ) -> dict[str, Any]:
        lines = [f"# {state['topic']}", ""]
        names = []
        for section in state.get("sections", []):
            level = self._heading_level(str(section.get("title") or ""))
            lines.append(f"{'#' * level} {section['title']}")
            lines.append("")
            lines.append(str(section.get("draft") or "").strip())
            lines.append("")
            for name in self._file_names(str(section.get("material") or "")):
                if name not in names:
                    names.append(name)
        if names:
            lines.append("## 参考资料")
            lines.append("")
            for index, name in enumerate(names, start=1):
                lines.append(f"{index}. 《{name}》")
            lines.append("")
        markdown = "\n".join(lines).strip() + "\n"
        from app.shared.file import parser as file_parser
        markdown = file_parser.normalize_markdown_tables(markdown)
        return {"markdown": markdown}

    @staticmethod
    def _file_names(
            xml: str,
    ) -> list[str]:
        try:
            root = fromstring(xml or "<files />")
        except Exception:
            return []
        return [
            node.get("name") or ""
            for node in root.findall("file")
            if node.get("name")
        ]

    def _build_graph(
            self,
            model: str,
            vector: str,
            wiki_score: float,
            chunk_score: float,
    ):
        graph = StateGraph(ReportState)
        graph.add_node(
            "background",
            partial(
                self._background,
                model=model,
                vector=vector,
                wiki_score=wiki_score,
                chunk_score=chunk_score,
            ),
        )
        graph.add_node("data", partial(self._data, model=model))
        graph.add_node("plan", partial(self._plan, model=model))
        graph.add_node(
            "research",
            partial(
                self._research,
                vector=vector,
                wiki_score=wiki_score,
                chunk_score=chunk_score,
            ),
        )
        graph.add_node("write", partial(self._write, model=model))
        graph.add_node("validate", partial(self._validate, model=model))
        graph.add_node("repair", partial(self._repair, model=model))
        graph.add_node("assemble", self._assemble)
        graph.add_edge(START, "background")
        graph.add_edge("background", "data")
        graph.add_edge("data", "plan")
        graph.add_edge("plan", "research")
        graph.add_edge("research", "write")
        graph.add_edge("write", "validate")
        graph.add_edge("validate", "repair")
        graph.add_edge("repair", "assemble")
        return graph.compile()

    async def generate(
            self,
            topic: str,
            requirements: str = "",
            template: str = "",
            template_path: str = "",
            model: str = "default",
            vector: str = "kb",
            wiki_score: float = 0.3,
            chunk_score: float = 0.4,
            thinking: bool = False,
    ) -> tuple[str, list[str]]:
        self.thinking = bool(thinking)
        graph = self._build_graph(
            model=model,
            vector=vector,
            wiki_score=wiki_score,
            chunk_score=chunk_score,
        )
        markdown = ""
        async for event in graph.astream(
                {
                    "topic": topic,
                    "requirements": requirements,
                    "template": template,
                    "template_path": template_path,
                },
                stream_mode="updates",
        ):
            node, values = next(iter(event.items()))
            if node == "assemble":
                markdown = str((values or {}).get("markdown") or "")
        return markdown, sorted(self.tools)


__all__ = ("ReportGraph",)
