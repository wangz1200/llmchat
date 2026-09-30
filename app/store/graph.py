from __future__ import annotations

import neo4j

from app import shared
from app.state import State


class BaseGraph:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def query(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def add(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def delete(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError


class Neo4jGraph(BaseGraph):

    @classmethod
    def check_id(
            cls,
            id_: str | int | list[str | int],
    ):
        ids = shared.util.list_(id_)
        ret = [
            int(i) for i in ids
        ]
        return ret

    @classmethod
    def check_relation(
            cls,
            relation: str,
    ) -> str:
        text = str(relation or "").strip()
        if not text:
            raise ValueError("图关系类型不能为空")
        if not text.replace("_", "").isalnum():
            raise ValueError(f"非法图关系类型: {relation}")
        return text.upper()

    def query(
            self,
            id_: str | int | list[str | int] | None = None,
            type_: str | list[str] | None = None,
            limit: int = 200,
            graph: str = "default",
    ):
        """
        检索图数据
        """
        filters = []
        params = {
            "limit": limit,
        }
        if id_:
            filters.append("n.id IN $ids")
            params["ids"] = self.check_id(id_)
        if type_:
            filters.append("n.type IN $types")
            params["types"] = shared.util.list_(type_)
        where_clause = "WHERE " + " AND ".join(filters) if filters else ""
        node_cypher = (
            "MATCH (n) "
            f"{where_clause} "
            "RETURN DISTINCT n AS node "
            "LIMIT $limit"
        )
        with self.state.graph.client.session(
            database=graph,
        ) as session:
            node_result = session.run(
                node_cypher,
                params,
            )
            nodes = [
                dict(record["node"])
                for record in node_result
            ]
            node_ids = [
                node["id"]
                for node in nodes
            ]
            link_result = session.run(
                (
                    "MATCH (source)-[r]->(target) "
                    "WHERE source.id IN $node_ids AND target.id IN $node_ids "
                    "RETURN DISTINCT source.id AS source, "
                    "target.id AS target, "
                    "type(r) AS relation "
                    "LIMIT $limit"
                ),
                {
                    "node_ids": node_ids,
                    "limit": limit,
                },
            )
            links = [
                {
                    "from": record["source"],
                    "to": record["target"],
                    "value": record["relation"],
                }
                for record in link_result
            ]
        return {
            "nodes": nodes,
            "links": links,
        }

    def add(
            self,
            data: dict | list[dict],
            graph: str = "default",
    ):
        """
        添加图数据
        其中data = [
            {
                "type": "node",
                "value": {
                    "key1": "value1",
                    "key2": "value2",
                }
            },
            {
                "type": "link",
                "value": {
                    "from": id1, 
                    "to": "id2",
                    "relation": "xxx"
                }
            }
        ]
        """
        rows = shared.util.list_(data)
        nodes = []
        links = []
        for item in rows:
            type_ = item["type"]
            value = item["value"]
            if type_ == "node":
                nodes.append(value)
            elif type_ == "link":
                relation = self.check_relation(
                    value["relation"]
                )
                link = {
                    "from": value["from"],
                    "to": value["to"],
                    "value": relation,
                }
                links.append(link)
            else:
                raise ValueError(f"不支持的图数据类型: {type_}")
        result = {
            "nodes": [],
            "links": [],
        }
        if nodes:
            result["nodes"] = self.state.graph.add_node(
                data=nodes,
                graph=graph,
            )
        if links:
            result["links"] = self.state.graph.add_link(
                data=links,
                graph=graph,
            )
        return result

    def delete(
            self,
            id_: str | int | list[str | int],
            graph: str = "default",
    ):
        """
        删除图数据
        """
        ids = self.check_id(id_=id_)
        if not ids:
            raise ValueError("删除图数据时 id_ 不能为空")
        return self.state.graph.delete_node(
            data=ids,
            graph=graph,
        )
