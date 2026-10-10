from __future__ import annotations

from pathlib import Path
import base64

from .base import *


class ReadFileTool(Tool):

    name = "io.read"
    description = "读取文件"
    registered = True

    def run(
            self,
            file_path: Annotated[str, Field(description="文件绝对路径")],
            encoding: Annotated[str, Field(description="文本编码；传入 base64 时按二进制读取并返回 base64")] = "utf-8",
            max_bytes: Annotated[int, Field(description="最大读取字节数，0 表示不限制")] = 1024 * 1024,
    ) -> str:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在：{path}")
        if not path.is_file():
            raise IsADirectoryError(f"目标不是文件：{path}")
        size = path.stat().st_size
        limit = int(max_bytes or 0)
        with path.open("rb") as f:
            data = f.read(limit if limit > 0 else -1)
        if encoding.lower() == "base64":
            content = base64.b64encode(data).decode("ascii")
        else:
            content = data.decode(encoding=encoding, errors="replace")
        if limit > 0 and size > limit:
            content += f"\n\n[文件内容已截断，原始大小 {size} 字节，当前读取 {limit} 字节]"
        return content


class WriteFileTool(Tool):

    name = "io.write"
    description = "写入文件"
    registered = True

    def run(
            self,
            file_path: Annotated[str, Field(description="文件绝对路径")],
            content: Annotated[str, Field(description="写入内容")],
            encoding: Annotated[str, Field(description="文本编码；传入 base64 时按二进制内容写入")] = "utf-8",
            append: Annotated[bool, Field(description="是否追加写入")] = False,
    ) -> str:
        path = Path(file_path)
        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        if encoding.lower() == "base64":
            data = base64.b64decode(content)
            mode = "ab" if append else "wb"
            with path.open(mode) as f:
                written = f.write(data)
        else:
            mode = "a" if append else "w"
            with path.open(mode, encoding=encoding) as f:
                written = f.write(content)
        return f"写入成功：{path}，写入长度：{written}"
