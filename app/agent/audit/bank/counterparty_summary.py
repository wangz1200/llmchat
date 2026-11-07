from __future__ import annotations

import re
from datetime import datetime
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
    resolve_columns,
    table_reference,
)


class CounterpartySummaryState(TypedDict, total=False):

    accounts: list[str]
    rows: list[dict]
    sql: str
    transactions: list[dict]
    counterparties: list[dict]
    warnings: list[str]
    result: dict


class CounterpartySummaryAgent:
    """汇总分析主体在客户账号一侧的第一手交易对手。"""

    MAX_ROWS = 100000
    SUBJECT_ID_COLUMNS = (
        "id_number", "identity_card", "身份证号", "身份证号码", "证件号码",
        "个人身份证号", "证件号",
    )

    def __init__(
            self,
            state: State,
            db: int | str,
            table: str,
            subject_type: str,
            subject: str,
            start_datetime: str | None = None,
            end_datetime: str | None = None,
            single_amount_min: str | int | float = 0,
            single_amount_max: str | int | float | None = None,
            counterparty_total_min: str | int | float = 0,
            counterparty_total_max: str | int | float | None = None,
            counterparty_account: str | None = None,
            counterparty_name: str | None = None,
            limit: int | None = None,
            sort: str = "total_amount_desc",
            max_rows: int = MAX_ROWS,
            source: dict | None = None,
            recursion_limit: int = 32,
    ):
        self.state = state
        self.db = db
        self.table = table
        self.source = dict(source) if source is not None else None
        self.recursion_limit = recursion_limit
        self.subject_type = str(subject_type or "").strip()
        self.subject_type_key = self._normalize_subject_type(self.subject_type)
        if self.subject_type_key in {"法人名称", "个人身份证号"}:
            values = re.split(r"[,，、;；]+", str(subject or ""))
            self.subjects = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        else:
            self.subjects = self._parse_accounts(subject)
        if not self.subjects:
            raise ValueError("分析主体不能为空")

        self.amount_min = decimal(single_amount_min, "single_amount_min")
        self.amount_max = (
            decimal(single_amount_max, "single_amount_max")
            if single_amount_max is not None else None
        )
        self.total_min = decimal(counterparty_total_min, "counterparty_total_min")
        self.total_max = (
            decimal(counterparty_total_max, "counterparty_total_max")
            if counterparty_total_max is not None else None
        )
        if self.amount_min < 0 or self.total_min < 0:
            raise ValueError("金额限制不能小于 0")
        if self.amount_max is not None and self.amount_max < self.amount_min:
            raise ValueError("single_amount_max 不能小于 single_amount_min")
        if self.total_max is not None and self.total_max < self.total_min:
            raise ValueError("counterparty_total_max 不能小于 counterparty_total_min")

        self.start = parse_datetime(start_datetime, "start_datetime")
        self.end = parse_datetime(end_datetime, "end_datetime")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start_datetime 必须早于 end_datetime")
        if sort not in {"total_amount_desc", "total_amount_asc", "total_count_desc", "last_time_desc"}:
            raise ValueError("sort 仅支持 total_amount_desc、total_amount_asc、total_count_desc、last_time_desc")
        self.sort = sort
        self.counterparty_accounts = self._parse_accounts(counterparty_account)
        self.counterparty_name = counterparty_name
        # 原工具兼容 limit 和 max_rows 参数，汇总使用全部符合条件的流水。
        bounded_int(max_rows, "max_rows", 1, self.MAX_ROWS)

    @classmethod
    def _normalize_subject_type(cls, value: str) -> str:
        text = str(value or "").strip().casefold()
        aliases = {
            "法人名称": "法人名称", "法人名": "法人名称", "corporate_name": "法人名称",
            "法人银行账号": "法人银行账号", "法人账号": "法人银行账号", "corporate_account": "法人银行账号",
            "个人身份证号": "个人身份证号", "身份证号": "个人身份证号", "personal_id": "个人身份证号",
            "个人银行账号": "个人银行账号", "个人账号": "个人银行账号", "personal_account": "个人银行账号",
            # 兼容历史请求：此前 subject_type 仅用于标记账号主体。
            "account": "法人银行账号", "account_no": "法人银行账号", "账户": "法人银行账号",
        }
        if text not in aliases:
            raise ValueError("subject_type 必须是法人名称、法人银行账号、个人身份证号或个人银行账号")
        return aliases[text]

    def _resolve_subject_accounts(
            self,
            dao,
            info: dict,
            table: str,
            subject_type: str,
            subjects: list[str],
    ) -> list[str]:
        if subject_type in {"法人银行账号", "个人银行账号"}:
            return subjects
        schema, table_name = normalize_table_reference(name=table, schema=info.get("schema"))
        available = {
            str(column.get("name"))
            for column in sa.inspect(dao.client).get_columns(table_name=table_name, schema=schema)
        }
        mapping = resolve_columns(available)
        account_column = mapping.get("customer_account")
        if not account_column:
            raise ValueError("数据表缺少客户账号字段")
        if subject_type == "法人名称":
            column = mapping.get("customer_name")
        else:
            folded = {name.casefold(): name for name in available}
            column = next(
                (folded[name.casefold()] for name in self.SUBJECT_ID_COLUMNS if name.casefold() in folded),
                None,
            )
        if not column:
            raise ValueError(f"数据表缺少 {subject_type} 对应字段")
        quote = dao.client.dialect.identifier_preparer.quote
        statement = sa.text(
            f"SELECT DISTINCT {quote(account_column)} AS account "
            f"FROM {table_reference(dao.client, schema, table_name)} "
            f"WHERE {quote(column)} IN :subjects AND {quote(account_column)} IS NOT NULL"
        ).bindparams(sa.bindparam("subjects", expanding=True))
        with dao.connect() as conn:
            rows = conn.execute(statement, {"subjects": subjects}).mappings().all()
        return list(dict.fromkeys(self._parse_accounts(",".join(str(row.get("account") or "") for row in rows))))

    @staticmethod
    def _empty_subject_result(*, db, table, subject_type, subject, warnings):
        return {
            "status": "empty", "complete": True, "result_truncated": False,
            "parameters": {"db": str(db), "table": str(table), "subject_type": subject_type, "subject": subject},
            "summary": {"counterparty_count": 0, "transaction_count": 0, "out_count": 0, "out_amount": "0", "in_count": 0, "in_amount": "0", "total_count": 0, "total_amount": "0", "net_amount": "0", "net_in": "0"},
            "items": [], "graph": "", "detail": "", "sql": [], "warnings": warnings,
        }

    def _query_rows(
            self,
            dao,
            info: dict,
            table: str,
            accounts: list[str],
            counterparty_accounts: list[str],
            amount_min: Decimal,
            amount_max: Decimal | None,
            start: datetime | None,
            end: datetime | None,
    ) -> tuple[list[dict], str]:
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
                "数据表缺少交易对手汇总字段: " + ", ".join(missing)
            )

        quote = dao.client.dialect.identifier_preparer.quote

        def selected_column(key: str, alias: str) -> str:
            actual = mapping.get(key)
            if actual:
                return f"{quote(actual)} AS {quote(alias)}"
            return f"CAST(NULL AS VARCHAR) AS {quote(alias)}"

        selected = [
            selected_column("sequence", "sequence"),
            selected_column("core_id", "core_id"),
            selected_column("customer_account", "customer_account"),
            selected_column("customer_name", "customer_name"),
            selected_column("bank_name", "bank_name"),
            selected_column("counterparty_account", "counterparty_account"),
            selected_column("debit_direction", "debit_direction"),
            selected_column("counterparty_name", "counterparty_name"),
            selected_column("counterparty_bank_name", "counterparty_bank_name"),
            selected_column("date", "transaction_date"),
            selected_column("time", "transaction_time"),
            selected_column("amount", "amount"),
            selected_column("balance", "balance"),
            selected_column("remark", "remark"),
            selected_column("summary", "summary"),
            selected_column("channel", "channel"),
        ]
        customer_ref = quote(mapping["customer_account"])
        counterparty_ref = quote(mapping["counterparty_account"])
        amount_ref = quote(mapping["amount"])
        conditions = [
            f"{customer_ref} IN :accounts",
            f"{customer_ref} IS NOT NULL",
            f"{counterparty_ref} IS NOT NULL",
            f"CAST({customer_ref} AS VARCHAR) <> ''",
            f"CAST({counterparty_ref} AS VARCHAR) <> ''",
            f"{amount_ref} >= :amount_min",
        ]
        params: dict = {
            "accounts": accounts,
            "amount_min": str(amount_min),
        }
        if amount_max is not None:
            conditions.append(f"{amount_ref} <= :amount_max")
            params["amount_max"] = str(amount_max)
        if counterparty_accounts:
            conditions.append(
                f"{counterparty_ref} IN :counterparty_accounts"
            )
            params["counterparty_accounts"] = counterparty_accounts
        date_column = mapping["date"]
        time_column = mapping["time"]
        date_ref = quote(date_column)
        time_ref = quote(time_column)
        if start:
            conditions.append(
                f"({date_ref} > :start_date OR "
                f"({date_ref} = :start_date AND {time_ref} >= :start_time))"
            )
            params["start_date"] = start.date()
            params["start_time"] = start.time()
        if end:
            conditions.append(
                f"({date_ref} < :end_date OR "
                f"({date_ref} = :end_date AND {time_ref} < :end_time))"
            )
            params["end_date"] = end.date()
            params["end_time"] = end.time()
        order = f"{date_ref}, {time_ref}"
        if mapping.get("sequence"):
            order += f", {quote(mapping['sequence'])}"
        statement = sa.text(
            "SELECT " + ", ".join(selected)
            + f" FROM {table_ref} WHERE "
            + " AND ".join(conditions)
            + f" ORDER BY {order}"
        ).bindparams(
            sa.bindparam("accounts", expanding=True),
            *([sa.bindparam("counterparty_accounts", expanding=True)]
              if counterparty_accounts else []),
        )
        with dao.connect() as conn:
            result = conn.execute(statement, params)
            rows = [dict(row) for row in result.mappings().all()]
        return rows, str(statement)

    @classmethod
    def _detail_rows(
            cls,
            rows: list[dict],
            accounts: set[str],
            counterparty_accounts: set[str],
            counterparty_name: str | None,
            allowed_accounts: set[str] | None = None,
            total_by_account: dict[str, str] | None = None,
            net_by_account: dict[str, str] | None = None,
    ) -> list[dict]:
        """返回主体第一手流水明细，不合并同一交易对手的多笔记录。"""
        details = []
        for row in rows:
            if row.get("raw_customer_account") not in accounts:
                continue
            sender = row["sender"]
            receiver = row["receiver"]
            subject_transaction = cls._subject_counterparty(row, accounts)
            if subject_transaction is None:
                continue
            is_out, account, name, bank = subject_transaction
            if not account or (
                allowed_accounts is not None and account not in allowed_accounts
            ):
                continue
            if counterparty_accounts and account not in counterparty_accounts:
                continue
            if counterparty_name and counterparty_name.casefold() not in (
                str(name or "").casefold()
            ):
                continue
            signed_amount = -row["amount"] if is_out else row["amount"]
            counterparty_total = (
                Decimal(total_by_account[account])
                if total_by_account and account in total_by_account
                else row["amount"]
            )
            details.append({
                "sequence": row.get("sequence") or row["id"],
                "core_id": row.get("core_id") or "",
                "account": account,
                "name": name or "",
                "bank": bank or "",
                "from": sender,
                "to": receiver,
                "from_name": row.get("customer_name", ""),
                "to_name": row.get("counterparty_name", ""),
                "from_bank": row.get("bank_name", ""),
                "to_bank": row.get("counterparty_bank_name", ""),
                "balance": str(row["balance"]) if row.get("balance") not in (None, "") else None,
                "balance_account": row.get("raw_customer_account", ""),
                "remark": row.get("remark", ""),
                "summary": row.get("summary", ""),
                "channel": row.get("channel", ""),
                "direction": "转出" if is_out else "转入",
                "debit_direction": row.get("debit_direction", ""),
                "time": row["ts"].isoformat(sep=" "),
                "amount": str(row["amount"]),
                "signed_amount": str(signed_amount),
                "out_count": 1 if is_out else 0,
                "out_amount": str(row["amount"] if is_out else Decimal(0)),
                "in_count": 0 if is_out else 1,
                "in_amount": str(Decimal(0) if is_out else row["amount"]),
                "total_count": 1,
                "total_amount": str(counterparty_total),
                "net_amount": (
                    str(Decimal(net_by_account[account]))
                    if net_by_account and account in net_by_account
                    else str(signed_amount)
                ),
                "net_in": str(signed_amount),
                "first_time": row["ts"].isoformat(sep=" "),
                "last_time": row["ts"].isoformat(sep=" "),
            })
        return details

    @staticmethod
    def _subject_counterparty(
            row: dict,
            accounts: set[str],
    ) -> tuple[bool, str, str, str] | None:
        sender = row["sender"]
        receiver = row["receiver"]
        if sender in accounts and receiver not in accounts:
            return (
                True,
                receiver,
                row["counterparty_name"],
                row["counterparty_bank_name"],
            )
        if receiver in accounts and sender not in accounts:
            return (
                False,
                sender,
                row["customer_name"],
                row["bank_name"],
            )
        return None

    @classmethod
    def _aggregate(
            cls,
            rows: list[dict],
            accounts: set[str],
            counterparty_accounts: set[str],
            counterparty_name: str | None,
            total_min: Decimal,
            total_max: Decimal | None,
            sort: str,
    ) -> list[dict]:
        groups: dict[str, dict] = {}
        for row in rows:
            if row.get("raw_customer_account") not in accounts:
                continue
            subject_transaction = cls._subject_counterparty(row, accounts)
            if subject_transaction is None:
                continue
            is_out, account, name, bank = subject_transaction
            if counterparty_accounts and account not in counterparty_accounts:
                continue
            if counterparty_name and counterparty_name.casefold() not in (
                    str(name or "").casefold()
            ):
                continue
            if not account:
                continue
            group = groups.setdefault(
                account,
                {
                    "account": account,
                    "name": name or "",
                    "bank": bank or "",
                    "out_count": 0,
                    "out_amount": Decimal(0),
                    "in_count": 0,
                    "in_amount": Decimal(0),
                    "first_time": row["ts"],
                    "last_time": row["ts"],
                },
            )
            if not group["name"] and name:
                group["name"] = name
            if not group["bank"] and bank:
                group["bank"] = bank
            if is_out:
                group["out_count"] += 1
                group["out_amount"] += row["amount"]
            else:
                group["in_count"] += 1
                group["in_amount"] += row["amount"]
            group["first_time"] = min(group["first_time"], row["ts"])
            group["last_time"] = max(group["last_time"], row["ts"])

        values = []
        for group in groups.values():
            total_amount = group["in_amount"] + group["out_amount"]
            # 往来总额是借方与贷方金额的合计，金额限制和排序按该总额执行。
            if total_amount < total_min:
                continue
            if total_max is not None and total_amount > total_max:
                continue
            values.append({
                "account": group["account"],
                "name": group["name"],
                "bank": group["bank"],
                "out_count": group["out_count"],
                "out_amount": str(group["out_amount"]),
                "in_count": group["in_count"],
                "in_amount": str(group["in_amount"]),
                "total_count": group["out_count"] + group["in_count"],
                "total_amount": str(total_amount),
                "net_amount": str(group["in_amount"] - group["out_amount"]),
                "net_in": str(group["in_amount"] - group["out_amount"]),
                "first_time": group["first_time"].isoformat(sep=" "),
                "last_time": group["last_time"].isoformat(sep=" "),
                "_total_amount": total_amount,
                "_last_time": group["last_time"],
            })
        key, descending = {
            "total_amount_desc": ("_total_amount", True),
            "total_amount_asc": ("_total_amount", False),
            "total_count_desc": ("total_count", True),
            "last_time_desc": ("_last_time", True),
        }[sort]
        if sort == "total_amount_desc":
            values.sort(
                key=lambda value: (
                    value["_total_amount"],
                    value["total_count"],
                    value["_last_time"],
                    value["account"],
                ),
                reverse=True,
            )
        elif sort == "total_count_desc":
            values.sort(
                key=lambda value: (
                    value["total_count"],
                    value["_total_amount"],
                    value["_last_time"],
                    value["account"],
                ),
                reverse=True,
            )
        elif sort == "last_time_desc":
            values.sort(
                key=lambda value: (
                    value["_last_time"],
                    value["_total_amount"],
                    value["total_count"],
                    value["account"],
                ),
                reverse=True,
            )
        else:
            values.sort(
                key=lambda value: (
                    value["_total_amount"],
                    -value["total_count"],
                    value["_last_time"],
                    value["account"],
                )
            )
        for value in values:
            value.pop("_total_amount", None)
            value.pop("_last_time", None)
        return values

    @staticmethod
    def _normalize_rows_with_stats(
            rows: list[dict],
    ) -> tuple[list[dict], int, int]:
        normalized = []
        unknown_direction_count = 0
        duplicate_count = 0
        seen_transaction_ids: set[tuple[str, str, str, str]] = set()
        for index, row in enumerate(rows, 1):
            flow = effective_flow(row)
            if flow is None:
                if clean_account(row.get("customer_account")) and clean_account(row.get("counterparty_account")):
                    unknown_direction_count += 1
                continue
            sender, receiver = flow["sender"], flow["receiver"]
            ts = combine_datetime(
                row.get("transaction_date"),
                row.get("transaction_time"),
            )
            if ts is None:
                continue
            sequence = str(row.get("sequence") or "").strip()
            core_id = str(row.get("core_id") or "").strip()
            identifier = core_id or sequence or f"row:{index}"
            if core_id or sequence:
                dedupe_key = (
                    identifier,
                    clean_account(row.get("customer_account")) or "",
                    clean_account(row.get("counterparty_account")) or "",
                    flow["direction"],
                )
                if dedupe_key in seen_transaction_ids:
                    duplicate_count += 1
                    continue
                seen_transaction_ids.add(dedupe_key)
            normalized.append({
                "id": identifier,
                "raw_customer_account": clean_account(
                    row.get("customer_account")
                ),
                "raw_counterparty_account": clean_account(
                    row.get("counterparty_account")
                ),
                "sender": sender,
                "receiver": receiver,
                "customer_name": flow["sender_name"],
                "bank_name": flow["sender_bank"],
                "counterparty_name": flow["receiver_name"],
                "counterparty_bank_name": flow["receiver_bank"],
                "debit_direction": flow["direction"],
                "ts": ts,
                "amount": decimal(
                    row.get("amount"),
                    "交易金额",
                ),
                "balance": row.get("balance"),
                "remark": str(row.get("remark") or "").strip(),
                "summary": str(row.get("summary") or "").strip(),
                "channel": str(row.get("channel") or "").strip(),
            })
        # 同一可靠流水标识只保留一条；不同流水仍按逐笔明细返回。
        return normalized, unknown_direction_count, duplicate_count

    @staticmethod
    def _parse_accounts(value) -> list[str]:
        if value is None:
            return []
        values = re.split(r"[,，、;；\s]+", str(value).strip())
        return list(dict.fromkeys(item for item in values if item))

    @staticmethod
    def _summary(items: list[dict]) -> dict:
        def decimal(key: str) -> Decimal:
            return sum(
                (Decimal(item[key]) for item in items),
                Decimal(0),
            )

        return {
            "counterparty_count": len(items),
            "transaction_count": sum(item["total_count"] for item in items),
            "out_count": sum(item["out_count"] for item in items),
            "out_amount": str(decimal("out_amount")),
            "in_count": sum(item["in_count"] for item in items),
            "in_amount": str(decimal("in_amount")),
            "total_count": sum(item["total_count"] for item in items),
            "total_amount": str(decimal("total_amount")),
            "net_amount": str(decimal("net_amount")),
            "net_in": str(decimal("net_in")),
        }

    @classmethod
    def _render_graph(
            cls,
            accounts: list[str],
            items: list[dict],
            target_label: str | None = None,
    ) -> str:
        if not items:
            return ""
        target = target_label or (
            accounts[0] if len(accounts) == 1 else "、".join(accounts)
        )
        lines = ["graph LR"]
        target_id = "N0"
        lines.append(
            f'    {target_id}["{cls._mermaid_escape(target)}"]'
        )
        node_ids = {account: f"N{index}" for index, account in enumerate(
            sorted({item["account"] for item in items}), 1
        )}
        labels = {}
        for item in items:
            labels.setdefault(
                item["account"],
                "<br/>".join(
                    cls._mermaid_escape(value)
                    for value in (item["name"], item["bank"], item["account"])
                    if value
                ),
            )
        for account, node_id in node_ids.items():
            lines.append(f'    {node_id}["{labels[account]}"]')
        for item in items:
            source_id = target_id if item["direction"] == "转出" else node_ids[item["account"]]
            target_node_id = node_ids[item["account"]] if item["direction"] == "转出" else target_id
            label = cls._mermaid_escape(
                f"{item['time']}<br/>¥{Decimal(item['amount']):,.2f}"
            )
            lines.append(
                f'    {source_id} -->|"{label}"| {target_node_id}'
            )
        return "\n".join(lines)

    @classmethod
    def _target_label(cls, rows: list[dict], accounts: list[str]) -> str:
        account_set = set(accounts)
        names = {}
        banks = {}
        for row in rows:
            if row["sender"] in account_set:
                names.setdefault(row["sender"], row["customer_name"])
                banks.setdefault(row["sender"], row["bank_name"])
            if row["receiver"] in account_set:
                names.setdefault(row["receiver"], row["counterparty_name"])
                banks.setdefault(row["receiver"], row["counterparty_bank_name"])
        if len(accounts) != 1:
            return "、".join(accounts)
        account = accounts[0]
        return "<br/>".join(
            str(value)
            for value in (names.get(account), banks.get(account), account)
            if value
        )

    @staticmethod
    def _render_detail(items: list[dict]) -> str:
        if not items:
            return ""
        lines = [
            "| 明细序号 | 流水序号 | 交易对手 | 交易方向 | 付款方 | 收款方 | "
            "交易时间 | 本笔金额 | 往来总额（借+贷） |",
            "|---:|---|---|---|---|---|---|---:|---:|",
        ]
        for index, item in enumerate(items, 1):
            lines.append(
                f"| {index} | {item['sequence']} | {item['name'] or '-'} | "
                f"{item['direction']} | {item['from']} | {item['to']} | "
                f"{item['time']} | ¥{Decimal(item['signed_amount']):,.2f} | "
                f"¥{Decimal(item['total_amount']):,.2f} |"
            )
        return "\n".join(lines)

    @staticmethod
    def _mermaid_escape(value: str) -> str:
        # Mermaid 节点/边标签使用 HTML 文本，保留 <br/> 换行标签；
        # 只转义会破坏语法的引号和反斜杠。
        return (
            str(value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", " ")
        )


    def _load(self, state: CounterpartySummaryState) -> dict:
        with database(self.state, self.db, self.source) as (dao, info):
            accounts = self._resolve_subject_accounts(
                dao=dao,
                info=info,
                table=self.table,
                subject_type=self.subject_type_key,
                subjects=self.subjects,
            )
            if not accounts:
                return {"accounts": []}
            rows, sql = self._query_rows(
                dao=dao,
                info=info,
                table=self.table,
                accounts=accounts,
                counterparty_accounts=self.counterparty_accounts,
                amount_min=self.amount_min,
                amount_max=self.amount_max,
                start=self.start,
                end=self.end,
            )
        return {"accounts": accounts, "rows": rows, "sql": sql}

    def _load_route(self, state: CounterpartySummaryState) -> str:
        return "summarize" if state["accounts"] else "finish"

    def _summarize(self, state: CounterpartySummaryState) -> dict:
        rows, unknown, duplicate = self._normalize_rows_with_stats(state["rows"])
        warnings = []
        if unknown:
            warnings.append(f"跳过 {unknown} 条无法识别借贷方向的流水")
        if duplicate:
            warnings.append(f"去重 {duplicate} 条重复流水，按可靠流水标识仅统计一次")
        counterparties = self._aggregate(
            rows=rows,
            accounts=set(state["accounts"]),
            counterparty_accounts=set(self.counterparty_accounts),
            counterparty_name=self.counterparty_name,
            total_min=self.total_min,
            total_max=self.total_max,
            sort=self.sort,
        )
        return {"transactions": rows, "counterparties": counterparties, "warnings": warnings}

    def _finish(self, state: CounterpartySummaryState) -> dict:
        accounts = state["accounts"]
        if not accounts:
            result = self._empty_subject_result(
                db=self.db,
                table=self.table,
                subject_type=self.subject_type_key,
                subject=self.subjects,
                warnings=["未找到与分析主体匹配的客户账号"],
            )
            return {"result": result}

        rows = state["transactions"]
        counterparties = state["counterparties"]
        rank = {item["account"]: index for index, item in enumerate(counterparties)}
        items = self._detail_rows(
            rows=rows,
            accounts=set(accounts),
            counterparty_accounts=set(self.counterparty_accounts),
            counterparty_name=self.counterparty_name,
            allowed_accounts=set(rank),
            total_by_account={item["account"]: item["total_amount"] for item in counterparties},
            net_by_account={item["account"]: item["net_amount"] for item in counterparties},
        )
        items.sort(key=lambda item: (rank[item["account"]], item["time"], item["sequence"]))
        result = {
            "status": "ok",
            "complete": True,
            "result_truncated": False,
            "parameters": {
                "db": str(self.db),
                "table": str(self.table),
                "subject_type": self.subject_type,
                "subject": accounts,
                "start_datetime": self.start.isoformat(sep=" ") if self.start else None,
                "end_datetime": self.end.isoformat(sep=" ") if self.end else None,
                "single_amount_min": str(self.amount_min),
                "single_amount_max": str(self.amount_max) if self.amount_max is not None else None,
                "counterparty_total_min": str(self.total_min),
                "counterparty_total_max": str(self.total_max) if self.total_max is not None else None,
                "sort": self.sort,
                "scope": "customer_account_first_hand_detail",
                "total_amount_definition": "in_amount + out_amount",
                "net_amount_definition": "in_amount - out_amount",
            },
            "summary": self._summary(counterparties),
            "items": items,
            "graph": self._render_graph(
                accounts=accounts,
                items=items,
                target_label=self._target_label(rows, accounts),
            ),
            "detail": self._render_detail(items),
            "sql": [state["sql"]],
            "warnings": state["warnings"],
        }
        return {"result": result}

    def _build(self):
        graph = StateGraph(CounterpartySummaryState)
        graph.add_node("load", self._load)
        graph.add_node("summarize", self._summarize)
        graph.add_node("finish", self._finish)
        graph.add_edge(START, "load")
        graph.add_conditional_edges(
            "load",
            self._load_route,
            {"summarize": "summarize", "finish": "finish"},
        )
        graph.add_edge("summarize", "finish")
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
