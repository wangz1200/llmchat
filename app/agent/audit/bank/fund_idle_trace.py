from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TypedDict

import sqlalchemy as sa
from langgraph.graph import END, START, StateGraph

from app.state import State
from .common import (
    bounded_int,
    clean_account,
    combine_datetime,
    database,
    decimal,
    effective_flow,
    normalize_table_reference,
    parse_datetime,
    positive_int,
    resolve_columns,
    table_reference,
)


class FundIdleTraceState(TypedDict, total=False):

    candidates: list[str]
    rows: list[dict]
    sql: str
    warnings: list[str]
    analysis: dict
    result: dict


class FundIdleTraceAgent:
    """识别在指定时间内达到回流比例的资金空转闭环。"""

    MAX_HOPS = 10
    DEFAULT_MAX_ACCOUNTS = 200
    DEFAULT_MAX_ROWS = 100000
    DEFAULT_MAX_RESULTS = 1000
    DEFAULT_MAX_STATES = 500000
    IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

    def __init__(
            self,
            state: State,
            db: int | str,
            table: str,
            days: int,
            min_amount: str | int | float,
            return_ratio: str | int | float,
            target_account: str | None = None,
            start_datetime: str | None = None,
            end_datetime: str | None = None,
            max_hops: int = MAX_HOPS,
            max_accounts: int = DEFAULT_MAX_ACCOUNTS,
            max_rows: int = DEFAULT_MAX_ROWS,
            max_results: int = DEFAULT_MAX_RESULTS,
            max_states: int = DEFAULT_MAX_STATES,
            source: dict | None = None,
            recursion_limit: int = 32,
    ):
        self.state = state
        self.db = db
        self.table = table
        self.source = dict(source) if source is not None else None
        self.recursion_limit = recursion_limit
        self.days = positive_int(days, "days")
        self.max_hops = min(positive_int(max_hops, "max_hops"), self.MAX_HOPS)
        self.max_accounts = bounded_int(max_accounts, "max_accounts", 1, self.DEFAULT_MAX_ACCOUNTS)
        self.max_rows = bounded_int(max_rows, "max_rows", 1, self.DEFAULT_MAX_ROWS)
        self.max_results = bounded_int(max_results, "max_results", 1, self.DEFAULT_MAX_RESULTS)
        self.max_states = bounded_int(max_states, "max_states", 1, self.DEFAULT_MAX_STATES)
        self.min_amount = decimal(min_amount, "min_amount")
        self.return_ratio = decimal(return_ratio, "return_ratio")
        if self.min_amount < 0:
            raise ValueError("min_amount 不能小于 0")
        if self.return_ratio <= 0:
            raise ValueError("return_ratio 必须大于 0")
        self.target_account = clean_account(target_account)
        self.start = parse_datetime(start_datetime, "start_datetime")
        self.end = parse_datetime(end_datetime, "end_datetime")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start_datetime 必须早于 end_datetime")

    def _query_cycle_accounts(
            self,
            graph: str,
            target_account: str | None,
            max_hops: int,
            max_accounts: int,
    ) -> tuple[list[str], list[str]]:
        limit = max_accounts + 1
        if target_account:
            cypher = """
            MATCH (root:Account {account_no: $target_account})
            WHERE root.cycle_member = true
              AND root.min_cycle_hops > 0
              AND root.min_cycle_hops <= $max_hops
            MATCH (a:Account)
            WHERE a.scc_id = root.scc_id
              AND a.cycle_member = true
              AND a.min_cycle_hops > 0
              AND a.min_cycle_hops <= $max_hops
            RETURN a.account_no AS account_no
            ORDER BY a.account_no
            LIMIT $limit
            """
            params = {
                "target_account": target_account,
                "max_hops": max_hops,
                "limit": limit,
            }
        else:
            cypher = """
            MATCH (a:Account)
            WHERE a.cycle_member = true
              AND a.min_cycle_hops > 0
              AND a.min_cycle_hops <= $max_hops
            RETURN a.account_no AS account_no
            ORDER BY a.account_no
            LIMIT $limit
            """
            params = {
                "max_hops": max_hops,
                "limit": limit,
            }
        rows = self.state.graph.query(
            cypher=cypher,
            parameters=params,
            graph=graph,
        )
        accounts = [
            clean_account(row.get("account_no"))
            for row in rows
        ]
        accounts = list(dict.fromkeys(account for account in accounts if account))
        warnings = []
        if len(accounts) > max_accounts:
            accounts = accounts[:max_accounts]
            warnings.append(
                f"图候选账户达到 max_accounts={max_accounts}，结果可能不完整"
            )
        return accounts, warnings

    def _query_transactions(
            self,
            dao,
            info: dict,
            table: str,
            accounts: list[str],
            min_amount: Decimal,
            start: datetime | None,
            end: datetime | None,
            max_rows: int,
    ) -> tuple[list[dict], str, bool]:
        schema, table_name = normalize_table_reference(
            name=table,
            schema=info.get("schema"),
        )
        table_ref = table_reference(
            dao.client,
            schema=schema,
            table=table_name,
        )
        available = {
            str(column.get("name"))
            for column in sa.inspect(dao.client).get_columns(
                table_name=table_name,
                schema=schema,
            )
        }
        mapping = resolve_columns(available)
        required = (
            "customer_account",
            "counterparty_account",
            "debit_direction",
            "amount",
            "date",
            "time",
        )
        missing = [key for key in required if key not in mapping]
        if missing:
            raise ValueError(
                "数据表缺少资金闭环字段: "
                + ", ".join(missing)
            )

        preparer = dao.client.dialect.identifier_preparer
        quote = preparer.quote
        selected = []

        def add_column(key: str, alias: str) -> None:
            actual = mapping.get(key)
            if actual:
                selected.append(f"{quote(actual)} AS {quote(alias)}")
            else:
                selected.append(f"CAST(NULL AS VARCHAR) AS {quote(alias)}")

        add_column("sequence", "sequence")
        add_column("core_id", "core_id")
        add_column("customer_account", "customer_account")
        add_column("customer_name", "customer_name")
        add_column("bank_name", "bank_name")
        add_column("counterparty_account", "counterparty_account")
        add_column("debit_direction", "debit_direction")
        add_column("counterparty_name", "counterparty_name")
        add_column("counterparty_bank_name", "counterparty_bank_name")
        add_column("date", "transaction_date")
        add_column("time", "transaction_time")
        add_column("amount", "amount")
        add_column("balance", "balance")
        add_column("remark", "remark")
        add_column("summary", "summary")
        add_column("channel", "channel")

        conditions = [
            f"({quote(mapping['customer_account'])} IN :accounts OR "
            f"{quote(mapping['counterparty_account'])} IN :accounts)",
            f"{quote(mapping['amount'])} >= "
            "CAST(:min_amount AS NUMERIC)",
            f"{quote(mapping['customer_account'])} IS NOT NULL",
            f"{quote(mapping['counterparty_account'])} IS NOT NULL",
            f"CAST({quote(mapping['customer_account'])} AS VARCHAR) <> ''",
            f"CAST({quote(mapping['counterparty_account'])} AS VARCHAR) <> ''",
            f"{quote(mapping['customer_account'])} <> "
            f"{quote(mapping['counterparty_account'])}",
        ]
        params: dict = {
            "accounts": accounts,
            # 通过 SQL 显式转换，兼容 SQLAlchemy text 在不同方言下
            # 对 Decimal 参数的绑定行为。
            "min_amount": str(min_amount),
            "max_rows": max_rows + 1,
        }
        date_column = mapping.get("date")
        time_column = mapping.get("time")
        if start and date_column:
            date_ref = quote(date_column)
            if time_column:
                time_ref = quote(time_column)
                conditions.append(
                    f"({date_ref} > :start_date OR "
                    f"({date_ref} = :start_date AND {time_ref} >= :start_time))"
                )
                params["start_date"] = start.date()
                params["start_time"] = start.time()
            else:
                conditions.append(f"{date_ref} >= :start_date")
                params["start_date"] = start.date()
        if end and date_column:
            date_ref = quote(date_column)
            if time_column:
                time_ref = quote(time_column)
                conditions.append(
                    f"({date_ref} < :end_date OR "
                    f"({date_ref} = :end_date AND {time_ref} < :end_time))"
                )
                params["end_date"] = end.date()
                params["end_time"] = end.time()
            else:
                conditions.append(f"{date_ref} < :end_date")
                params["end_date"] = end.date()

        order_parts = []
        if date_column:
            order_parts.append(quote(date_column))
        if time_column:
            order_parts.append(quote(time_column))
        if mapping.get("sequence"):
            order_parts.append(quote(mapping["sequence"]))
        if not order_parts:
            order_parts.append(quote(mapping["customer_account"]))

        statement = sa.text(
            "SELECT "
            + ", ".join(selected)
            + f" FROM {table_ref} WHERE "
            + " AND ".join(conditions)
            + " ORDER BY "
            + ", ".join(order_parts)
            + " LIMIT :max_rows"
        ).bindparams(sa.bindparam("accounts", expanding=True))
        with dao.connect() as conn:
            result = conn.execute(statement, params)
            rows = [dict(row) for row in result.mappings().all()]
        truncated = len(rows) > max_rows
        if truncated:
            rows = rows[:max_rows]
        return rows, str(statement), truncated

    def _analyze(
            self,
            rows: list[dict],
            candidates: set[str],
            days: int,
            min_amount: Decimal,
            return_ratio: Decimal,
            target_account: str | None,
            max_hops: int,
            max_results: int,
            max_states: int,
    ) -> dict:
        normalized, unknown_direction_count = self._normalize_rows_with_stats(rows)
        outgoing: dict[str, list[dict]] = defaultdict(list)
        for row in normalized:
            if row["sender"] and row["receiver"]:
                outgoing[row["sender"]].append(row)
        for values in outgoing.values():
            values.sort(key=lambda row: (row["ts"], row["sort_id"]))

        initials = [
            row
            for row in normalized
            if row["sender"] in candidates
            and row["receiver"] in candidates
            and row["sender"] != row["receiver"]
            and row["amount"] >= min_amount
            and (target_account is None or row["sender"] == target_account)
        ]
        loops = []
        state_count = 0
        incomplete = False
        for initial in initials:
            if state_count >= max_states:
                incomplete = True
                break
            loop, used_states = self._trace_initial(
                initial=initial,
                outgoing=outgoing,
                candidates=candidates,
                days=days,
                return_ratio=return_ratio,
                max_hops=max_hops,
                state_budget=max_states - state_count,
            )
            state_count += used_states
            if loop:
                loops.append(loop)
            if used_states >= max_states - state_count and state_count >= max_states:
                incomplete = True
                break

        confirmed = [loop for loop in loops if loop["confirmed"]]
        unqualified = [loop for loop in loops if not loop["confirmed"]]
        confirmed.sort(
            key=lambda loop: (
                loop["first_qualified_at"] or datetime.max,
                loop["initial_time"],
                loop["initial_id"],
            )
        )
        selected = confirmed[:max_results]
        for index, loop in enumerate(selected, 1):
            loop["loop_id"] = f"CL-{index:03d}"
        warnings = []
        if incomplete:
            warnings.append(
                f"路径状态达到 max_states={max_states}，结果可能不完整"
            )
        if len(confirmed) > max_results:
            warnings.append(
                f"确认闭环共 {len(confirmed)} 条，仅展示前 {max_results} 条"
            )
        if unknown_direction_count:
            warnings.append(
                f"跳过 {unknown_direction_count} 条无法识别借贷方向的流水"
            )
        return {
            "summary": {
                "candidate_account_count": len(candidates),
                "transaction_count": len(normalized),
                "initial_transaction_count": len(initials),
                "analysed_loop_count": len(loops),
                "confirmed_loop_count": len(confirmed),
                "unqualified_loop_count": len(unqualified),
                "state_count": state_count,
                "displayed_loop_count": len(selected),
            },
            "loops": [self._public_loop(loop) for loop in selected],
            "warnings": warnings,
        }

    def _trace_initial(
            self,
            initial: dict,
            outgoing: dict[str, list[dict]],
            candidates: set[str],
            days: int,
            return_ratio: Decimal,
            max_hops: int,
            state_budget: int,
    ) -> tuple[dict | None, int]:
        root = initial["sender"]
        deadline = initial["ts"]
        from datetime import timedelta

        deadline += timedelta(days=days)
        returns: dict[str, dict] = {}
        all_paths: list[tuple[dict, ...]] = []
        best: dict[tuple[str, frozenset[str]], datetime] = {}
        states = 0
        stack = [
            (
                initial["receiver"],
                initial["ts"],
                (initial,),
                frozenset((root, initial["receiver"])),
                (initial["id"],),
            )
        ]
        while stack:
            if states >= state_budget:
                break
            current, last_ts, path, visited, used = stack.pop()
            states += 1
            state_key = (current, visited)
            previous = best.get(state_key)
            if previous is not None and previous <= last_ts:
                continue
            best[state_key] = last_ts
            edge_count = len(path)
            for next_row in outgoing.get(current, ()):
                if next_row["id"] in used:
                    continue
                if next_row["ts"] <= last_ts or next_row["ts"] > deadline:
                    continue
                if edge_count + 1 > max_hops:
                    continue
                target = next_row["receiver"]
                if not target:
                    continue
                if target == root:
                    returns[next_row["id"]] = next_row
                    candidate_path = path + (next_row,)
                    path_key = tuple(row["id"] for row in candidate_path)
                    if not any(
                        tuple(row["id"] for row in saved) == path_key
                        for saved in all_paths
                    ):
                        all_paths.append(candidate_path)
                    continue
                if target not in candidates or target in visited:
                    continue
                stack.append(
                    (
                        target,
                        next_row["ts"],
                        path + (next_row,),
                        visited | {target},
                        used + (next_row["id"],),
                    )
                )
        if not returns:
            return None, states

        ordered = sorted(
            returns.values(),
            key=lambda row: (row["ts"], row["sort_id"]),
        )
        return_amount = sum(
            (row["amount"] for row in ordered),
            Decimal(0),
        )
        cumulative = Decimal(0)
        first_qualified = None
        for row in ordered:
            cumulative += row["amount"]
            if (
                    initial["amount"] > 0
                    and cumulative / initial["amount"] * Decimal(100)
                    >= return_ratio
            ):
                first_qualified = row
                break
        return {
            "initial_id": initial["id"],
            "initial_core": initial.get("core_id") or "",
            "initial_sequence": initial.get("sequence") or "",
            "root_account": root,
            "first_hop": initial["receiver"],
            "initial_time": initial["ts"],
            "initial_amount": initial["amount"],
            "return_count": len(returns),
            "return_amount": return_amount,
            "return_ratio": (
                return_amount / initial["amount"] * Decimal(100)
                if initial["amount"] > 0
                else Decimal(0)
            ),
            "first_qualified_at": (
                first_qualified["ts"] if first_qualified else None
            ),
            "confirmed": first_qualified is not None,
            "path_rows": all_paths[0],
            "all_paths": all_paths,
        }, states

    @classmethod
    def _normalize_rows_with_stats(cls, rows: list[dict]) -> tuple[list[dict], int]:
        normalized = []
        fallback_index = 0
        unknown_direction_count = 0
        for row in rows:
            flow = effective_flow(row)
            if flow is None:
                if clean_account(row.get("customer_account")) and clean_account(row.get("counterparty_account")):
                    unknown_direction_count += 1
                continue
            sender, receiver = flow["sender"], flow["receiver"]
            amount = decimal(row.get("amount"), "交易金额")
            ts = combine_datetime(
                row.get("transaction_date"),
                row.get("transaction_time"),
            )
            if ts is None:
                continue
            sequence = row.get("sequence")
            sequence_text = str(sequence).strip() if sequence is not None else ""
            core_id = str(row.get("core_id") or "").strip()
            identifier = core_id or sequence_text
            if not identifier:
                fallback_index += 1
                identifier = "fallback:" + str(fallback_index)
            # Excel 将同一笔转账的 OUT/IN 镜像流水按一笔真实转账展示。
            # 只有核心流水号基础部分、有效方向、金额均一致时才归并，
            # 避免把不同交易的同额流水误合并。
            mirror_key = cls._mirror_transaction_key(
                core_id=core_id,
                sender=sender,
                receiver=receiver,
                amount=amount,
            )
            normalized.append({
                "id": identifier,
                "mirror_key": mirror_key,
                "sort_id": sequence_text or identifier,
                "sequence": sequence_text,
                "core_id": core_id,
                "sender": sender,
                "receiver": receiver,
                "customer_name": flow["sender_name"],
                "bank_name": flow["sender_bank"],
                "counterparty_name": flow["receiver_name"],
                "counterparty_bank_name": flow["receiver_bank"],
                "debit_direction": flow["direction"],
                "ts": ts,
                "amount": amount,
                "balance": row.get("balance"),
                "balance_account": clean_account(row.get("customer_account")),
                "account_balances": {
                    clean_account(row.get("customer_account")): str(row["balance"])
                } if row.get("balance") not in (None, "") else {},
                "remark": str(row.get("remark") or "").strip(),
                "summary": str(row.get("summary") or "").strip(),
                "channel": str(row.get("channel") or "").strip(),
            })
        dedup = {}
        for row in normalized:
            saved = dedup.setdefault(row["mirror_key"] or row["id"], row)
            saved["account_balances"].update(row["account_balances"])
            for key in ("remark", "summary", "channel"):
                if not saved[key]:
                    saved[key] = row[key]
        return list(dedup.values()), unknown_direction_count

    @staticmethod
    def _mirror_transaction_key(
            core_id: str,
            sender: str,
            receiver: str,
            amount: Decimal,
    ) -> str | None:
        match = re.fullmatch(r"(.+?)(?:_(?:OUT|IN))", core_id, re.IGNORECASE)
        if not match:
            return None
        return f"mirror:{match.group(1)}|{sender}|{receiver}|{amount}"

    @classmethod
    def _public_loop(cls, loop: dict) -> dict:
        first_at = loop["first_qualified_at"]
        elapsed = (
            (first_at - loop["initial_time"]).total_seconds() / 86400
            if first_at
            else None
        )
        path = [row["sender"] for row in loop["path_rows"]]
        path.append(loop["path_rows"][-1]["receiver"])
        return {
            "loop_id": loop.get("loop_id", ""),
            "initial_transaction_id": loop["initial_id"],
            "initial_core": loop["initial_core"],
            "initial_sequence": loop.get("initial_sequence") or "",
            "root_account": loop["root_account"],
            "first_hop": loop["first_hop"],
            "initial_time": loop["initial_time"].isoformat(sep=" "),
            "initial_amount": str(loop["initial_amount"]),
            "return_count": loop["return_count"],
            "return_amount": str(loop["return_amount"]),
            "return_ratio": float(loop["return_ratio"]),
            "first_qualified_at": (
                first_at.isoformat(sep=" ") if first_at else None
            ),
            "elapsed_days": round(elapsed, 6) if elapsed is not None else None,
            "confirmed": loop["confirmed"],
            "path": path,
            "path_count": len(loop.get("all_paths", ())),
            "paths": [
                [row["sender"] for row in rows] + [rows[-1]["receiver"]]
                for rows in loop.get("all_paths", ())
            ],
            "path_transactions": [
                [cls._public_transaction(row) for row in rows]
                for rows in loop.get("all_paths", ())
            ],
        }

    @staticmethod
    def _public_transaction(row: dict) -> dict:
        return {
            "id": row["id"],
            "sort_id": str(row.get("sort_id", "")),
            "sender": row["sender"],
            "receiver": row["receiver"],
            "customer_name": row.get("customer_name", ""),
            "bank_name": row.get("bank_name", ""),
            "counterparty_name": row.get("counterparty_name", ""),
            "counterparty_bank_name": row.get("counterparty_bank_name", ""),
            "amount": str(row["amount"]),
            "time": row["ts"].isoformat(sep=" "),
            "balance": str(row["balance"]) if row.get("balance") not in (None, "") else None,
            "balance_account": row.get("balance_account", ""),
            "account_balances": dict(row.get("account_balances") or {}),
            "remark": row.get("remark", ""),
            "summary": row.get("summary", ""),
            "channel": row.get("channel", ""),
        }

    def _empty_result(
            self,
            db,
            table: str,
            days: int,
            min_amount: Decimal,
            return_ratio: Decimal,
            warnings: list[str],
    ) -> dict:
        return {
            "status": "empty",
            "complete": not bool(warnings),
            "parameters": {
                "db": str(db),
                "table": str(table),
                "days": days,
                "min_amount": str(min_amount),
                "return_ratio": str(return_ratio),
            },
            "summary": {
                "candidate_account_count": 0,
                "transaction_count": 0,
                "initial_transaction_count": 0,
                "analysed_loop_count": 0,
                "confirmed_loop_count": 0,
                "unqualified_loop_count": 0,
                "state_count": 0,
                "displayed_loop_count": 0,
            },
            "loops": [],
            "sql": [],
            "warnings": warnings,
        }

    def _resolve_graph_name(self) -> str:
        graph = getattr(self.state.config, "graph", None)
        name = str(getattr(graph, "name", "audit") or "audit").strip()
        if name == "default":
            name = "neo4j"
        if not self.IDENTIFIER_PATTERN.fullmatch(name):
            raise ValueError("图数据库名称格式不合法")
        if self.state.graph is None:
            raise RuntimeError("图数据库未初始化")
        return name

    @staticmethod
    def _unique_strings(values: list[str]) -> list[str]:
        return list(dict.fromkeys(str(value) for value in values if value))

    def _candidates(self, state: FundIdleTraceState) -> dict:
        accounts, warnings = self._query_cycle_accounts(
            graph=self._resolve_graph_name(),
            target_account=self.target_account,
            max_hops=self.max_hops,
            max_accounts=self.max_accounts,
        )
        return {"candidates": accounts, "warnings": warnings}

    def _candidate_route(self, state: FundIdleTraceState) -> str:
        return "load" if state["candidates"] else "finish"

    def _load(self, state: FundIdleTraceState) -> dict:
        with database(self.state, self.db, self.source) as (dao, info):
            rows, sql, truncated = self._query_transactions(
                dao=dao,
                info=info,
                table=self.table,
                accounts=state["candidates"],
                min_amount=self.min_amount,
                start=self.start,
                end=self.end,
                max_rows=self.max_rows,
            )
        warnings = list(state["warnings"])
        if truncated:
            warnings.append(f"流水结果达到 max_rows={self.max_rows}，分析结果可能不完整")
        return {"rows": rows, "sql": sql, "warnings": warnings}

    def _find_loops(self, state: FundIdleTraceState) -> dict:
        analysis = self._analyze(
            rows=state["rows"],
            candidates=set(state["candidates"]),
            days=self.days,
            min_amount=self.min_amount,
            return_ratio=self.return_ratio,
            target_account=self.target_account,
            max_hops=self.max_hops,
            max_results=self.max_results,
            max_states=self.max_states,
        )
        return {"analysis": analysis}

    def _finish(self, state: FundIdleTraceState) -> dict:
        if not state["candidates"]:
            result = self._empty_result(
                db=self.db,
                table=self.table,
                days=self.days,
                min_amount=self.min_amount,
                return_ratio=self.return_ratio,
                warnings=state["warnings"] or ["未找到满足图属性条件的闭环候选账户"],
            )
            return {"result": result}
        analysis = state["analysis"]
        warnings = self._unique_strings(state["warnings"] + analysis["warnings"])
        result = {
            **analysis,
            "warnings": warnings,
            "status": "partial" if warnings else "ok",
            "complete": not warnings,
            "parameters": {
                "db": str(self.db),
                "table": str(self.table),
                "days": self.days,
                "min_amount": str(self.min_amount),
                "return_ratio": str(self.return_ratio),
                "target_account": self.target_account,
                "max_hops": self.max_hops,
            },
            "sql": [state["sql"]],
        }
        return {"result": result}

    def _build(self):
        graph = StateGraph(FundIdleTraceState)
        graph.add_node("select_accounts", self._candidates)
        graph.add_node("load", self._load)
        graph.add_node("find_loops", self._find_loops)
        graph.add_node("finish", self._finish)
        graph.add_edge(START, "select_accounts")
        graph.add_conditional_edges(
            "select_accounts",
            self._candidate_route,
            {"load": "load", "finish": "finish"},
        )
        graph.add_edge("load", "find_loops")
        graph.add_edge("find_loops", "finish")
        graph.add_edge("finish", END)
        return graph.compile()

    def stream(self):
        graph = self._build()
        for event in graph.stream(
                {},
                config={"recursion_limit": self.recursion_limit},
                stream_mode="updates",
        ):
            node, values = next(iter(event.items()))
            yield {"type": "node", "node": node, "values": values}

    def run(self) -> dict:
        graph = self._build()
        return graph.invoke({}, config={"recursion_limit": self.recursion_limit})["result"]
