from __future__ import annotations

import base64
import datetime
import hashlib
import time
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

__all__ = (
    "util",
)


class Date:

    def __init__(self):
        super().__init__()

    def now(self):
        n = int(time.time())
        return n

    def str_(self):
        n = datetime.datetime.now()
        return n.strftime("%Y-%m-%d %H:%M:%S")


class Markdown:

    def __init__(self):
        pass

    def table(
            self,
            data: list[list],
    ):
        if not data:
            raise Exception('数据不能为空')
        table = "| " + " | ".join(data[0]) + " |\n" + "|---" * len(data[0]) + "|\n"
        for row in data[1:]:
            table += "| " + " | ".join(map(str, row)) + " |\n"
        return table

    def read_table(
            self,
            table: str
    ):
        pass

    def convert_html_table_to_markdown(
            self,
            content: str,
    ):
        soup = BeautifulSoup(
            markup=content,
            features="lxml",
        )
        tables = soup.find_all('table')
        result = []
        for table in tables:
            rows = table.find_all('tr')
            if not rows:
                continue
            table_data = []
            for row in rows:
                row_data = []
                for cell in row.find_all(['th', 'td']):
                    text = cell.get_text(strip=True).replace('\n', ' ')
                    rowspan = int(cell.get('rowspan', 1))
                    colspan = int(cell.get('colspan', 1))
                    if rowspan > 1 or colspan > 1:
                        text = f"[{text}]"
                    row_data.append(text)
                if row_data:
                    table_data.append(row_data)
            if table_data:
                max_cols = max(len(row) for row in table_data)
                for row in table_data:
                    while len(row) < max_cols:
                        row.append("")
                if len(table_data) > 0:
                    header = table_data[0]
                    header_row = "| " + " | ".join(header) + " |"
                    separator = "| " + " | ".join(["---"] * len(header)) + " |"
                    body_rows = []
                    for row in table_data[1:]:
                        body_row = "| " + " | ".join(row) + " |"
                        body_rows.append(body_row)
                    table_md = "\n".join([header_row, separator] + body_rows)
                    result.append(table_md)
        return "\n\n".join(result)


class Image:

    def to_base64(
            self,
            file_path: str | Path,
    ):
        p = Path(file_path)
        if p.exists():
            with p.open(mode="rb") as f:
                img = f.read()
        b64 = base64.b64encode(img).decode("utf8")
        return b64

    @classmethod
    def base64_(
            cls,
            file_path: str | Path,
    ):
        p = Path(file_path)
        if p.exists():
            with p.open(mode="rb") as f:
                img = f.read()
        b64 = base64.b64encode(img).decode("utf8")
        return b64


class Text:

    def split(
            self,
            text: str,
            size: int = 1000,
            overlap: int = 200,
    ):
        length = len(text)
        chunks = []
        if length < size:
            chunks.append(text)
        else:
            start = 0
            end = 0
            while start + size <= length:
                end = start + size
                if end >= length:
                    end = length
                chunk = text[start:end]
                chunks.append(chunk)
                start = (
                    end - overlap
                    if start + size + overlap <= length
                    else start + size
                )
            if end != length - 1:
                chunk = text[end:]
                chunks.append(chunk)
        return chunks


class File:

    pass


class Util:

    def __init__(self):
        super().__init__()
        self.date = Date()
        self.markdown = Markdown()
        self.image = Image()
        self.text = Text()

    def list_(
            self,
            data: Any,
            sep: str = ","
    ):
        if data is None:
            return []
        if isinstance(data, str):
            data = data.split(sep)
        if not isinstance(data, list):
            data = [data, ]
        return data

    def md5(
            self,
            content: bytes,
    ):
        return hashlib.md5(content).hexdigest()

    def dict_(
            self,
            data: Any,
    ):
        if isinstance(data, dict):
            return data
        return {}


util = Util()
