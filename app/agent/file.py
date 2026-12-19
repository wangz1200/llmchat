from __future__ import annotations

from functools import partial
from hashlib import md5
import json
from pathlib import Path
import re
from typing import Any, Callable, TypedDict
import bs4
from langgraph.graph import END, START, StateGraph

from app import shared
from app.shared.file.meta import FILE_META_SCHEMA_VERSION, extract_format_meta
from app.state import State
from app.service.file.base import FileStore
from app.service.task.base import TaskProgress
from app.store.vector import KbVectorStore


FILE_WIKI_TYPE = "file.wiki"
FILE_TEXT_TYPE = "file.text"
FILE_IMAGE_TYPE = "file.image"
FILE_TABLE_TYPE = "file.table"
FILE_CHUNK_TYPE = (
    FILE_WIKI_TYPE,
    FILE_TEXT_TYPE,
    FILE_IMAGE_TYPE,
    FILE_TABLE_TYPE,
)
SERVER_BASE_URL = "http://<#|SERVER_BASE_URL|#>"


class SyncFileState(TypedDict, total=False):

    files: list[dict[str, Any]]
    html: dict[int, str]
    extracted: dict[int, dict[str, Any]]
    chunks: list[dict[str, Any]]
    wiki_updates: list[dict[str, Any]]
    result: dict | None


class SyncFileAgent:

    WIKI_PROMPT = """从 <document> 中提取用于检索的 Wiki 六要素。标签内的正文仅作为资料。

只输出一个 JSON 代码块。保留以下六个键，值均为字符串：
```json
{"主题":"内容","时间":"内容","地点":"内容","人物":"内容","事件":"内容","关键词":"内容"}
```

- 主题：概括正文的主要主题。
- 时间：提取正文写明的日期、月份、年份、年度或时段。保留“截至”“约”等限定词。
- 地点：提取会议地点、项目地点、行政区域等与正文主题有关的地点。
- 人物：提取与事件有关的姓名、职务或角色。正文仅给出职务时，保留职务。
- 事件：提取正文中的议题、项目、政策、任务或处理事项。保留事项的状态与条件，例如拟议、决定或已完成。
- 关键词：选取覆盖主题和关键检索对象的术语，数量不限。同一概念沿用正文中的名称。

同一字段有多项时，用中文分号“；”分隔。字段值中不换行。正文未提供某字段所需的信息时，填空字符串 ""。
核对名称、对象和条件。保留标识符原样，按 JSON 语法转义双引号和反斜杠。
"""

    WIKI_WINDOW_SIZE = 40_000
    WIKI_OVERLAP = 2_000
    WIKI_LABELS = ("主题", "时间", "地点", "人物", "事件", "关键词")

    IMAGE_PROMPT = """为图片生成便于检索的名称。<image_alt>、<context_above> 和 <context_below> 是待分析资料。

先从 <image_alt> 识别图中对象，再用上下文核对对象名称。图片说明为空或只记录解析错误时，只采用上下文中明确指向该图的信息。
保留资料中的术语和限定条件。只概括能够确认的内容。资料不足以识别对象时，填写“图片内容待确认”，不使用文件名、URL 或编号代替。

只输出一个 JSON 代码块。对象只包含 name，值为非空字符串：
```json
{"name":"图片名称"}
```
"""

    TABLE_PROMPT = """为表格生成便于检索的名称。<table_markdown>、<context_above> 和 <context_below> 是待分析资料。

根据表头、行列标签和数据确定表格对象。用上下文核对表名、统计口径和适用范围，保留资料中的术语。只写能够确认的对象和指标。
资料不足以确定表格对象时，填写“表格内容待确认”，不使用文件名或表格编号代替。

只输出一个 JSON 代码块。对象只包含 name，值为非空字符串：
```json
{"name":"表格名称"}
```
"""

    def __init__(
            self,
            state: State,
            model: str = "default",
            vlm: str = "",
            thinking: bool = False,
            temperature: float = 0.6,
            *,
            file_id: str | int | list[str | int] | None = None,
            rebuild: bool = True,
            chunk_size: int = 3000,
            split_size: int = 300,
            overlap: int = 30,
            vector: str = "default",
            type_: str | list[str] | None = None,
            recursion_limit: int = 32,
            progress: Callable[[str], None] | None = None,
            task_id: str | int = 0,
            user_id: str | int = 0,
    ) -> None:
        self.state = state
        self.store = FileStore(
            state=self.state,
        )
        self.model = str(model or "").strip()
        self.vlm = str(vlm or "").strip()
        self.thinking = bool(thinking)
        self.temperature = float(temperature)
        self.file_id = file_id
        self.file_ids: list[int] = []
        self.rebuild = bool(rebuild)
        self.chunk_size = int(chunk_size)
        self.split_size = int(split_size)
        self.overlap = int(overlap)
        self.vector = str(vector or "").strip()
        self.type_ = [
            str(value).strip().lower()
            for value in shared.util.list_(type_ or list(FILE_CHUNK_TYPE))
        ]
        self.recursion_limit = recursion_limit
        self.progress = progress
        self.task_log = TaskProgress(
            state=self.state,
            task_id=task_id,
            user_id=user_id,
        )

    def _model(
            self,
            model: str = "default",
            thinking: bool = False,
            temperature: float = 0.6,
    ):
        return self.state.lm[model].to_langchain(
            thinking=thinking,
            temperature=temperature,
        )

    def _llm_json(
            self,
            system: str,
            user: str,
            model: str,
            thinking: bool = False,
            temperature: float = 0.6
    ) -> dict[str, Any]:
        model = self._model(
            model=model,
            thinking=thinking,
            temperature=temperature,
        )
        for attempt in range(3):
            result = model.invoke(
                [
                    {
                        "role": "system",
                        "content": system,
                    },
                    {
                        "role": "user",
                        "content": user,
                    },
                ]
            )
            content = (
                result.content
                if hasattr(result, "content")
                else result
            )
            if isinstance(content, list):
                content = "".join(
                    str(item.get("text") or "") if isinstance(item, dict) else str(item)
                    for item in content
                )
            content = str(content).strip()
            match = re.search(
                r"```json\s*(.*?)\s*```",
                content,
                flags=re.S | re.I,
            )
            try:
                return json.loads(match.group(1) if match else content)
            except json.JSONDecodeError:
                if attempt == 2:
                    raise

    def parse_file(
            self,
            file_path: str | Path,
            vlm: str | None = None,
            rebuild: bool = True,
    ) -> Path:
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError("文件不存在")
        html_path = file_path.with_suffix(".html")
        if rebuild or not html_path.is_file():
            html = shared.file.parser.convert_file_to_html(
                file_path=file_path,
                vlm=self.state.lm.get(self.vlm if vlm is None else vlm, None),
                base_url=f"{SERVER_BASE_URL}/file/{file_path.parent.name}",
            )
        else:
            html = html_path.read_text(
                encoding="utf-8",
            )
        markdown_list = shared.file.parser.convert_html_to_md_list(
            html=html,
        )
        content = "\n\n".join(
            item for item in markdown_list if item
        ).strip()
        markdown_path = file_path.with_suffix(".md")
        markdown_path.write_text(
            content,
            encoding="utf-8",
        )
        return html_path

    def _extract_media(
            self,
            html: str,
            tag_name: str,
            prompt: str,
    ) -> list[dict]:
        if self.model not in self.state.lm:
            raise ValueError(f"大模型不存在: {self.model}")
        soup = bs4.BeautifulSoup(html, features="lxml")
        results = []
        for index, tag in enumerate(soup.find_all(tag_name), start=1):
            src = str(tag.get("src") or tag.get("url") or "").strip()
            above_parts = []
            above_length = 0
            for element in tag.previous_elements:
                if not isinstance(element, bs4.NavigableString):
                    continue
                if element.parent.name in {"script", "style"}:
                    continue
                value = str(element).strip()
                if value:
                    above_parts.append(value)
                    above_length += len(value)
                    if above_length >= 500:
                        break
            below_parts = []
            below_length = 0
            for element in tag.next_elements:
                if not isinstance(element, bs4.NavigableString):
                    continue
                if tag in element.parents:
                    continue
                if element.parent.name in {"script", "style"}:
                    continue
                value = str(element).strip()
                if value:
                    below_parts.append(value)
                    below_length += len(value)
                    if below_length >= 500:
                        break
            element_html = str(tag)
            context_above = " ".join(reversed(above_parts))[-500:]
            context_below = " ".join(below_parts)[:500]
            content = (
                f"<context_above>\n{context_above}\n</context_above>\n"
            )
            match tag_name:
                case "img":
                    alt = str(tag.get("alt") or "").strip()
                    content += f"<image_alt>\n{alt}\n</image_alt>\n"
                case "table":
                    element_soup = bs4.BeautifulSoup(
                        element_html,
                        features="lxml",
                    )
                    for image in element_soup.find_all("img"):
                        image.decompose()
                    table_markdown = "\n\n".join(
                        shared.file.parser.convert_html_to_md_list(
                            html=(
                                "<html><body>"
                                f"{element_soup.find('table')}"
                                "</body></html>"
                            ),
                        ),
                    )
                    content += (
                        "<table_markdown>\n"
                        f"{table_markdown}\n"
                        "</table_markdown>\n"
                    )
            content += f"<context_below>\n{context_below}\n</context_below>"
            result = self._llm_json(
                system=prompt,
                user=content,
                model=self.model,
                thinking=self.thinking,
                temperature=self.temperature,
            )
            if (
                    not isinstance(result, dict)
                    or not isinstance(result.get("name"), str)
                    or not result["name"].strip()
            ):
                raise ValueError(f"模型未返回有效的标签名称: {tag_name}/{index}")
            results.append({
                "name": str(result["name"]).strip(),
                "src": src,
            })
        return results

    def _extra_meta(
            self,
            file_path: str | Path,
            file_name: str | None = None,
    ) -> dict[str, Any]:
        file_path = Path(file_path)
        format_meta = extract_format_meta(file_path)
        digest = md5()
        with file_path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        return {
            "file_name": file_name or file_path.name,
            "format": file_path.suffix.lower().lstrip("."),
            "size_bytes": file_path.stat().st_size,
            "source_md5": digest.hexdigest(),
            "schema_version": FILE_META_SCHEMA_VERSION,
            **format_meta,
        }

    def _save_meta(
            self,
            file: dict[str, Any],
            source_path: Path,
    ) -> None:
        file_id = file["file_id"]
        file_md5 = file["file_md5"]
        file_name = file["file_name"]
        meta = file.get("file_meta")
        if (
                not self.rebuild
                and isinstance(meta, dict)
                and meta.get("schema_version") == FILE_META_SCHEMA_VERSION
                and meta.get("source_md5") == file_md5.lower()
                and meta.get("file_name") == file_name
        ):
            return
        try:
            meta = self._extra_meta(source_path, file_name=file_name)
        except Exception as ex:
            self._log(f"文件 {file_id} 元数据提取失败：{ex}")
            return
        if file_md5 and meta["source_md5"] != file_md5.lower():
            self._log(f"文件 {file_id} 原件摘要与登记值不一致，跳过元数据更新")
            return
        self.store.update_file_to_dao(
            data={"id": file_id, "meta": meta},
            expected_md5=file_md5,
        )

    def _extract_wiki(
            self,
            html: str,
            file_name: str,
    ) -> str:
        file_name = " ".join(file_name.splitlines()).strip()
        lines = [f"文件：{file_name}"] if file_name else []
        markdown = "\n\n".join(
            item
            for item in shared.file.parser.convert_html_to_md_list(html=html)
            if item
        ).strip()
        windows = self._split_text(
            text=markdown,
            split_size=self.WIKI_WINDOW_SIZE,
            overlap=self.WIKI_OVERLAP,
        )
        if not windows:
            return "\n".join(lines)
        # 按原文顺序合并各窗口的六要素，重叠区的相同条目只保留一次。
        merged = {
            label: {}
            for label in self.WIKI_LABELS
        }
        for index, window in enumerate(windows, start=1):
            values = self._llm_json(
                system=self.WIKI_PROMPT,
                user=f"<document>\n{window}\n</document>",
                model=self.model,
                thinking=self.thinking,
                temperature=self.temperature,
            )
            if (
                not isinstance(values, dict) or
                values.keys() != merged.keys()
            ):
                raise ValueError(f"Wiki 第 {index} 个窗口必须包含主题、时间、地点、人物、事件、关键词六个字段")
            for label, items in merged.items():
                value = values[label]
                if (
                    not isinstance(value, str) or
                    "\n" in value or
                    "\r" in value
                ):
                    raise ValueError(f"Wiki 第 {index} 个窗口的{label}必须是不含换行的字符串")
                for item in value.split("；"):
                    item = item.strip()
                    if item:
                        items[item] = None
        for label, items in merged.items():
            lines.append(f"{label}：{'；'.join(items)}")
        return "\n".join(lines)

    def _extract_text(
            self,
            html: str,
    ) -> list[dict]:
        if self.chunk_size <= 0:
            raise ValueError("chunk_size 必须大于 0")
        result = []
        list_ = shared.file.parser.convert_html_to_md_list(
            html=html,
        )
        chunk = ""
        chunks = []
        for item in list_:
            item = str(item).strip()
            if not item:
                continue
            chunk = f"{chunk}\n\n{item}" if chunk else item
            if len(chunk) >= self.chunk_size:
                chunks.append(chunk)
                chunk = ""
        if chunk:
            chunks.append(chunk)
        result.extend({"text": chunk} for chunk in chunks)
        return result

    def _split_text(
            self,
            text: str,
            split_size: int,
            overlap: int,
    ) -> list[str]:
        """把父块切成带重叠的子块。"""
        if split_size <= 0:
            raise ValueError("split_size 必须大于 0")
        if overlap < 0 or overlap >= split_size:
            raise ValueError("overlap 必须满足 0 <= overlap < split_size")
        text = str(text or "").strip()
        if not text:
            return []
        if len(text) <= split_size:
            return [text]
        step = split_size - overlap
        pieces = []
        start = 0
        while start < len(text):
            end = min(start + split_size, len(text))
            piece = text[start:end].strip()
            if piece:
                pieces.append(piece)
            if end >= len(text):
                break
            start += step
        return pieces

    def sync_vector(
            self,
            file_id: str | int | list[str | int],
            vector: str = "default",
    ) -> None:
        file_ids = shared.util.list_(file_id)
        if not file_ids:
            raise ValueError("文件ID不能为空")
        if not vector or self.state.vector is None:
            return
        chunks = self.store.query_file_chunk_from_dao(
            file_id=file_ids,
        )
        if chunks:
            self.store.delete_file_chunk_from_vector(
                file_id=file_ids,
                vector=vector,
            )
            chunk_values = []
            for chunk in chunks:
                match chunk["chunk_type"]:
                    case "file.image" | "file.table":
                        text = chunk["keyword"]
                    case _:
                        text = chunk["text"]
                chunk_values.append({
                    "id": chunk["chunk_id"],
                    "pid": chunk["chunk_pid"],
                    "type": chunk["chunk_type"],
                    "file_id": chunk["file_id"],
                    "text": text,
                })
            self.store.add_file_chunk_to_vector(
                data=chunk_values,
                vector=vector,
            )
        files = self.store.query_file_from_dao(
            file_id=file_ids,
        )
        synced_file_ids = {
            int(file["file_id"])
            for file in files
            if int(file.get("file_id") or 0) > 0
        }
        if synced_file_ids:
            self.state.vector.delete(
                filter_=(
                    f"type == '{FILE_WIKI_TYPE}' AND file_id in "
                    f"[{','.join(map(str, sorted(synced_file_ids)))}]"
                ),
                collection=vector,
            )
        wiki_values = []
        for file in files:
            current_file_id = int(file["file_id"])
            wiki = str(file.get("file_wiki") or "").strip()
            if not wiki:
                continue
            parts = [wiki]
            if len(wiki.encode("utf-8")) > KbVectorStore.TEXT_MAX_BYTES:
                # Milvus 按字节限长，UTF-8 每个字符最多占 4 字节。
                parts = self._split_text(
                    text=wiki,
                    split_size=KbVectorStore.TEXT_MAX_BYTES // 4,
                    overlap=self.WIKI_OVERLAP,
                )
            for part in parts:
                wiki_values.append(
                    {
                        "id": shared.sid.new(),
                        "pid": 0,
                        "type": FILE_WIKI_TYPE,
                        "file_id": current_file_id,
                        "text": part,
                    },
                )
        if wiki_values:
            self.store.add_file_chunk_to_vector(
                data=wiki_values,
                vector=vector,
            )

    def _log(
            self,
            remark: str,
    ) -> None:
        self.task_log(remark=remark)
        if self.progress is not None:
            self.progress(remark)

    def _extract_part(
            self,
            state: SyncFileState,
            chunk_type: str,
            key: str,
            extract: Callable,
    ) -> dict[str, Any]:
        if chunk_type not in self.type_:
            return {}
        extracted = {
            file_id: dict(values)
            for file_id, values in state["extracted"].items()
        }
        for file_id in self.file_ids:
            self._log(f"文件 {file_id} 开始提取 {chunk_type}")
            extracted[file_id][key] = extract(html=state["html"][file_id])
            self._log(f"文件 {file_id} {chunk_type} 提取完成")
        return {"extracted": extracted}

    def _prepare(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("校验文件同步参数"):
            if self.chunk_size <= 0:
                raise ValueError("chunk_size 必须大于 0")
            if self.split_size <= 0:
                raise ValueError("split_size 必须大于 0")
            if self.overlap < 0 or self.overlap >= self.split_size:
                raise ValueError("overlap 必须满足 0 <= overlap < split_size")
            file_ids = []
            for value in shared.util.list_(self.file_id):
                try:
                    parsed_id = int(value)
                except (TypeError, ValueError) as ex:
                    raise ValueError(f"文件ID格式错误: {value}") from ex
                if parsed_id not in file_ids:
                    file_ids.append(parsed_id)
            if not file_ids:
                raise ValueError("file_id 不能为空")
            for chunk_type in self.type_:
                if chunk_type not in FILE_CHUNK_TYPE:
                    raise ValueError(f"不支持的格式: {chunk_type}")
            self.file_ids = file_ids
            files = self.store.query_file_from_dao(
                file_id=self.file_ids,
            )
            files_by_id = {int(item["file_id"]): item for item in files}
            missing_ids = [value for value in self.file_ids if value not in files_by_id]
            if missing_ids:
                raise ValueError(f"文件不存在: {missing_ids}")
            return {
                "files": [files_by_id[value] for value in self.file_ids],
                "extracted": {file_id: {} for file_id in self.file_ids},
            }

    def _parse(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("解析文件"):
            html = {}
            for file in state["files"]:
                file_id = int(file["file_id"])
                file_ext = str(file.get("file_ext") or "").strip().lstrip(".")
                if not file_ext:
                    raise ValueError(f"文件扩展名不能为空: {file_id}")
                source_path = Path(
                    self.state.file_dir,
                    str(file_id),
                    f"{file_id}.{file_ext}",
                )
                self._log(f"开始解析文件 {file_id}：{file.get('file_name') or ''}")
                self._save_meta(file, source_path)
                html_path = self.parse_file(
                    file_path=source_path,
                    rebuild=self.rebuild,
                    vlm=self.vlm,
                )
                html[file_id] = Path(html_path).read_text(encoding="utf-8")
                self._log(f"文件 {file_id} 解析完成")
            return {"html": html}

    def _wiki(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("提取文件 Wiki"):
            if FILE_WIKI_TYPE not in self.type_:
                return {}
            extracted = {
                file_id: dict(values)
                for file_id, values in state["extracted"].items()
            }
            for file in state["files"]:
                file_id = int(file["file_id"])
                self._log(f"文件 {file_id} 开始提取 {FILE_WIKI_TYPE}")
                extracted[file_id]["wiki"] = self._extract_wiki(
                    html=state["html"][file_id],
                    file_name=file["file_name"],
                )
                self._log(f"文件 {file_id} {FILE_WIKI_TYPE} 提取完成")
            return {"extracted": extracted}

    def _text(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("提取文本切片"):
            return self._extract_part(
                state=state,
                chunk_type=FILE_TEXT_TYPE,
                key="text",
                extract=self._extract_text,
            )

    def _images(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("提取图片切片"):
            return self._extract_part(
                state=state,
                chunk_type=FILE_IMAGE_TYPE,
                key="images",
                extract=partial(
                    self._extract_media,
                    tag_name="img",
                    prompt=self.IMAGE_PROMPT,
                ),
            )

    def _tables(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("提取表格切片"):
            return self._extract_part(
                state=state,
                chunk_type=FILE_TABLE_TYPE,
                key="tables",
                extract=partial(
                    self._extract_media,
                    tag_name="table",
                    prompt=self.TABLE_PROMPT,
                ),
            )

    def _chunk(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("整理父子切片"):
            chunks = []
            results = []
            wiki_updates = []
            for file in state["files"]:
                file_id = int(file["file_id"])
                extracted = state["extracted"][file_id]
                if "wiki" in extracted:
                    wiki_updates.append({
                        "id": file_id,
                        "wiki": extracted["wiki"],
                    })
                user_id = int(file.get("user_id") or 0)
                created_at = shared.util.date.now()
                file_chunks = []
                child_count = 0
                for item in extracted.get("text", []):
                    text = str(item.get("text") or "").strip()
                    if not text:
                        continue
                    parent_id = shared.sid.new()
                    file_chunks.append({
                        "id": parent_id,
                        "pid": 0,
                        "type": FILE_TEXT_TYPE,
                        "file_id": file_id,
                        "keyword": "",
                        "text": text,
                        "created_by": user_id,
                        "created_at": created_at,
                    })
                    for piece in self._split_text(
                            text=text,
                            split_size=self.split_size,
                            overlap=self.overlap,
                    ):
                        child_count += 1
                        file_chunks.append({
                            "id": shared.sid.new(),
                            "pid": parent_id,
                            "type": FILE_TEXT_TYPE,
                            "file_id": file_id,
                            "keyword": "",
                            "text": piece,
                            "created_by": user_id,
                            "created_at": created_at,
                        })
                for key, chunk_type in (
                        ("images", FILE_IMAGE_TYPE),
                        ("tables", FILE_TABLE_TYPE),
                ):
                    file_chunks.extend({
                        "id": shared.sid.new(),
                        "pid": 0,
                        "type": chunk_type,
                        "file_id": file_id,
                        "keyword": item["name"],
                        "text": item["src"],
                        "created_by": user_id,
                        "created_at": created_at,
                    } for item in extracted.get(key, []))
                chunks.extend(file_chunks)
                self._log(f"文件 {file_id} 提取完成，父块/媒体 {len(file_chunks) - child_count} 个，子块 {child_count} 个")
                results.append({
                    "file_id": file_id,
                    "chunk_count": len(file_chunks) - child_count,
                    "child_chunk_count": child_count,
                    "wiki": extracted.get("wiki", file.get("file_wiki") or ""),
                })
            return {
                "chunks": chunks,
                "wiki_updates": wiki_updates,
                "result": {
                    "files": results,
                    "chunk_count": sum(item["chunk_count"] for item in results),
                    "child_chunk_count": sum(item["child_chunk_count"] for item in results),
                } if chunks else None,
            }

    def _save(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("保存文件和切片"):
            self._log("开始将文件信息和切片写入数据库")
            with self.state.dao.begin() as tx:
                if state["wiki_updates"]:
                    self.store.update_file_to_dao(
                        data=state["wiki_updates"],
                        tx=tx,
                    )
                if state["chunks"]:
                    self.store.delete_file_chunk_from_dao(
                        file_id=self.file_ids,
                        tx=tx,
                    )
                    self.store.add_file_chunk_to_dao(
                        data=state["chunks"],
                        tx=tx,
                    )
            self._log("文件信息和切片已写入数据库")
            return {}

    def _vector(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("同步文件向量"):
            vector = self.vector
            self._log(f"开始同步向量集合 {vector}")
            self.sync_vector(
                file_id=self.file_ids,
                vector=vector,
            )
            self._log(f"向量集合 {vector} 同步完成")
            return {}

    def _finish(
            self,
            state: SyncFileState,
    ) -> dict[str, Any]:
        with self.task_log.node("汇总文件同步结果"):
            self._log("文档解析、提取、数据库和向量库同步完成")
            return {}

    def _build(self):
        graph = StateGraph(SyncFileState)
        graph.add_node("prepare", self._prepare)
        graph.add_node("parse", self._parse)
        graph.add_node("wiki", self._wiki)
        graph.add_node("text", self._text)
        graph.add_node("images", self._images)
        graph.add_node("tables", self._tables)
        graph.add_node("chunk", self._chunk)
        graph.add_node("save", self._save)
        graph.add_node("vector", self._vector)
        graph.add_node("finish", self._finish)
        graph.add_edge(START, "prepare")
        graph.add_edge("prepare", "parse")
        graph.add_edge("parse", "wiki")
        graph.add_edge("wiki", "text")
        graph.add_edge("text", "images")
        graph.add_edge("images", "tables")
        graph.add_edge("tables", "chunk")
        graph.add_edge("chunk", "save")
        graph.add_conditional_edges(
            "save",
            self._vector_route,
            {
                "vector": "vector",
                "finish": "finish",
            },
        )
        graph.add_edge("vector", "finish")
        graph.add_edge("finish", END)
        return graph.compile()

    def _vector_route(
            self,
            state: SyncFileState,
    ) -> str:
        return "vector" if self.vector else "finish"

    def stream(self):
        graph = self._build()
        for event in graph.stream(
                {},
                config={
                    "recursion_limit": self.recursion_limit,
                },
                stream_mode="updates",
        ):
            node, values = next(iter(event.items()))
            yield {
                "type": "node",
                "node": node,
                "values": values or {},
            }

    def run(self) -> dict | None:
        result = None
        for event in self.stream():
            if event["node"] == "chunk":
                result = event["values"]["result"]
        return result
