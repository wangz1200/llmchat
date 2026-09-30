from __future__ import annotations

from collections import defaultdict
import re

from neo4j import GraphDatabase

from ..util import util


__all__ = (
    "Graph",
    "Neo4j",
)


class Graph:

    def __init__(
            self,
            *args,
            **kwargs,
    ):
        super().__init__()
        self.client = None

    def create(
            self,
            name: str,
    ):
        raise NotImplementedError

    def upsert(self, *args, **kwargs):
        raise NotImplementedError

    def insert(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def insert_node(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def insert_link(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def drop(
            self,
            name: str,
    ):
        raise NotImplementedError

    def add_node(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def delete_node(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def add_link(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError

    def delete_link(
            self,
            *args,
            **kwargs,
    ):
        raise NotImplementedError


class Neo4j(Graph):

    IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

    def __init__(
            self,
            host: str = "127.0.0.1",
            port: int | str = 7687,
            user: str = "neo4j",
            password: str = "neo4j",
            name: str = "default",
            **kwargs,
    ):
        super().__init__()
        self.host=host
        self.port=port
        self.user=user
        self.password=password
        self.name=name
        self.client = GraphDatabase.driver(
            uri=f"bolt://{host}:{port}",
            auth=(self.user, self.password),
            max_connection_lifetime=30 * 60,
            max_connection_pool_size=50,
            connection_acquisition_timeout=2 * 60
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        try:
            self.client.close()
        finally:
            self.client = None

    def create(
            self,
            name: str,
    ):
        with self.client.session(
            database="system"
        ) as session:
            session.run(f"create database {name} if not exists")

    def drop(
            self,
            name: str,
    ):
        with self.client.session(
            database="system"
        ) as session:
            session.run(f"drop database {name} if exists")

    def query(
            self,
            cypher: str,
            parameters: dict | None = None,
            graph: str = "default",
    ) -> list[dict]:
        """
        执行 Cypher 查询

        Args:
            cypher: Cypher 查询语句
            parameters: 查询参数
            graph: 数据库名称
        """
        with self.client.session(database=graph) as session:
            result = session.run(cypher, parameters or {})
            return [record.data() for record in result]
        
    def insert(
            self,
            data: dict | list[dict],
            graph: str = "default",
    ) -> dict:
        """
        添加图数据。
        """
        if not isinstance(data, dict):
            raise ValueError("图数据必须是 dict")
        node_list = util.list_(data.get("nodes") or [])
        link_list = util.list_(data.get("links") or [])
        return {
            "nodes": self.insert_node(
                data=node_list,
                graph=graph,
            ) if node_list else [],
            "links": self.insert_link(
                data=link_list,
                graph=graph,
            ) if link_list else [],
        }

    def insert_node(
            self,
            data: dict | list[dict],
            graph: str = "default",
    ) -> list[dict]:
        """
        批量添加节点。
        """
        data = util.list_(data)
        batch = defaultdict(list)
        for item in data:
            if "label" not in item or "id" not in item:
                continue
            label = item["label"]
            props = dict(item)
            props.pop("label")
            batch[label].append({
                "id": item["id"],
                "props": props,
            })
        list_ = []
        with self.client.session(
            database=graph,
        ) as session:
            for label, rows in batch.items():
                cypher = (
                    f"UNWIND $batch AS row "
                    f"MERGE (n:{label} {{id: row.id}}) "
                    f"ON CREATE SET n += row.props "
                    f"ON MATCH SET n += row.props "
                    f"RETURN n"
                )
                result = session.run(
                    cypher,
                    batch=rows,
                )
                list_.extend(dict(record["n"]) for record in result)
        return list_
    
    def delete_node(
            self,
            data: str | int | list[str | int],
            pk: str = "id",
            label: str = "",
            graph: str = "default",
    ) -> int:
        """
        批量删除节点及其关联关系

        Args:
            data: 节点主键值或主键值列表
            label: 节点标签，为空时不限制标签
            pk: 主键字段名，默认为 "id"
            graph: 数据库名称

        Returns:
            删除的节点数量
        """
        id_list = util.list_(data)

        if not id_list:
            return 0

        def _delete_node(tx):
            # 根据 label 是否为空构建不同的 MATCH 语句
            if label:
                cypher = (
                    f"UNWIND $id_list AS id "
                    f"MATCH (n:{label} {{{pk}: id}}) "
                    f"DETACH DELETE n "
                    f"RETURN count(n) as count"
                )
            else:
                cypher = (
                    f"UNWIND $id_list AS id "
                    f"MATCH (n {{{pk}: id}}) "
                    f"DETACH DELETE n "
                    f"RETURN count(n) as count"
                )
            result = tx.run(cypher, id_list=id_list)
            record = result.single()
            return record["count"] if record else 0

        with self.client.session(database=graph) as session:
            return session.execute_write(_delete_node)

    def insert_link(
            self,
            data: dict | list[dict],
            graph: str = "default",
    ) -> list[dict]:
        """
        批量添加关系。
        """
        data = util.list_(data)
        batch = defaultdict(list)
        for item in data:
            if "from" not in item or "to" not in item or "value" not in item:
                continue
            value = item["value"]
            props = dict(item)
            props.pop("from")
            props.pop("to")
            props.pop("value")
            batch[value].append({
                "from": item["from"],
                "to": item["to"],
                "props": props,
            })
        list_ = []
        with self.client.session(
            database=graph,
        ) as session:
            for value, rows in batch.items():
                cypher = (
                    f"UNWIND $batch AS row "
                    f"MATCH (a {{id: row.from}}) "
                    f"MATCH (b {{id: row.to}}) "
                    f"MERGE (a)-[r:{value}]->(b) "
                    f"ON CREATE SET r += row.props "
                    f"ON MATCH SET r += row.props "
                    f"RETURN r"
                )
                result = session.run(
                    cypher,
                    batch=rows,
                )
                list_.extend(dict(record["r"]) for record in result)
        return list_

    def delete_link(
            self,
            data: dict | list[dict],
            pk: str = "id",
            graph: str = "default",
    ) -> int:
        """
        删除关系（边）

        Args:
            data: 关系数据字典或列表，每个字典包含：
                - from: 起始节点主键值
                - to: 目标节点主键值
                - value: 关系类型，为空时删除所有关系
            pk: 节点主键字段名，用于 MATCH 匹配，默认为 "id"
            graph: 数据库名称

        Returns:
            删除的关系数量
        """
        data_list = util.list_(data)

        # 标准化数据
        batch = []
        for item in data_list:
            if "from" not in item:
                raise ValueError("data 必须包含 'from' 字段")
            if "to" not in item:
                raise ValueError("data 必须包含 'to' 字段")

            batch.append({
                "from": item["from"],
                "to": item["to"],
                "value": item.get("value", ""),
            })

        def _delete_link(tx):
            # 按关系类型分组批量处理（空 value 归为一组表示删除所有）
            groups = defaultdict(list)
            for row in batch:
                groups[row['value']].append(row)

            total_deleted = 0
            for relation_type, rows in groups.items():
                if relation_type:  # 指定了关系类型
                    query = (
                        f"UNWIND $batch AS row "
                        f"MATCH (a {{{pk}: row.from}})-[r:{relation_type}]->(b {{{pk}: row.to}}) "
                        f"DELETE r "
                        f"RETURN count(r) as count"
                    )
                else:  # value 为空，删除所有关系
                    query = (
                        f"UNWIND $batch AS row "
                        f"MATCH (a {{{pk}: row.from}})-[r]->(b {{{pk}: row.to}}) "
                        f"DELETE r "
                        f"RETURN count(r) as count"
                    )
                result = tx.run(query, batch=rows)
                for record in result:
                    total_deleted += record["count"]
            return total_deleted

        with self.client.session(database=graph) as session:
            return session.execute_write(_delete_link)

