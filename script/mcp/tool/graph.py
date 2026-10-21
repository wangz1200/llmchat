from __future__ import annotations

import json

from .base import *


class ExecuteCypherTool(Tool):

    name = "graph_cypher_execute"
    description = "执行 Cypher 语句"
    registered = False

    def run(
            self,
            cypher: Annotated[str, Field(description="Cypher 语句")],
            graph: Annotated[bool | str, Field(description="图数据库")] = True,
    ):
        if self.state.graph is None:
            raise RuntimeError("图数据库未初始化")

        graph_name = self.state.config.graph.name if graph is True else graph
        if not graph_name:
            raise ValueError("图数据库不能为空")

        rows = self.state.graph.query(
            cypher=cypher,
            graph=str(graph_name),
        )
        if not rows:
            return "\n\n".join([
                f"# 图数据库 `{graph_name}` Cypher 执行结果",
                "> 返回行数：0",
            ])

        columns = list(rows[0].keys())
        data = [columns]
        for row in rows:
            data.append([
                self._format_value(
                    row.get(column),
                )
                for column in columns
            ])

        return "\n\n".join([
            f"# 图数据库 `{graph_name}` Cypher 执行结果",
            f"> 返回行数：{len(rows)}",
            "",
            shared.util.markdown.table(data),
        ])

    @staticmethod
    def _format_value(value):
        if value is None:
            return ""
        if isinstance(value, (dict, list, tuple)):
            return json.dumps(
                value,
                ensure_ascii=False,
                default=str,
            )
        return str(value)
