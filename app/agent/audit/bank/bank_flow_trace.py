from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time as time_type, timedelta
from decimal import Decimal, InvalidOperation
from sys import maxsize
from typing import Literal, TypedDict

import sqlalchemy as sa
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command

from app.shared.db.dao import DAO
from app.state import State
from .common import bounded_int, database, normalize_table_reference, resolve_columns


REASON_OUT_LIMIT = "转出金额超过上限"
REASON_POOL = "进入庞大资金池"
REASON_NO_MORE = "当前账户后续流水已查完"
REASON_MAX_HOPS = "达到最大追踪跳数"
REASON_MAX_STATES = "达到最大追踪状态数"

WARNING_NO_RECORD = "您输入的转账记录不存在，请核对原始数据。"
WARNING_NO_INCOMING = "当日及T+1均未定位到匹配入账流水。"

REQUIRED_COLUMNS = (
    "customer_account",
    "counterparty_account",
    "debit_direction",
    "amount",
    "date",
    "time",
)

DEBIT_VALUES = ("借", "借方", "D", "d")
CREDIT_VALUES = ("贷", "贷方", "C", "c")


@dataclass
class _Trace:

    dao: DAO
    reference: str
    mapping: dict[str, str]
    columns: list[str]
    refs: dict[str, str]
    sql: list[str] = field(default_factory=list)
    states: int = 0
    limited: bool = False

    @property
    def quote(self):
        return self.dao.client.dialect.identifier_preparer.quote


@dataclass
class _Node:

    transfer: dict
    incoming: dict | None = None
    transfers: list[_Node] = field(default_factory=list)
    reason: str = REASON_NO_MORE
    mark: datetime | None = None


@dataclass
class _Scan:

    node: _Node
    depth: int
    cursor: datetime
    pool: Decimal = Decimal(0)
    spent: Decimal = Decimal(0)
    seen: set[str] = field(default_factory=set)


class _TraceContext(TypedDict):

    dao: DAO
    schema: str | None


class BankFlowTraceState(TypedDict, total=False):

    trace: _Trace
    initial: dict | None
    incoming: dict | None
    root: _Node
    scan: _Scan
    pending: list[tuple[_Node, int]]
    rows: list[dict]
    window_end: datetime
    paths: list[dict]
    result: dict


class BankFlowTraceAgent:
    """从原始流水出发追踪后续资金流向。"""

    MAX_HOPS = 10
    MAX_STATES = 100000
    MAX_RESULTS = 100

    def __init__(
            self,
            state: State,
            db: int | str,
            table: str,
            local_account: str | None = None,
            counterparty_account: str = "",
            transfer_amount: str | int | float | None = None,
            transfer_date: str | None = None,
            transaction_time: str = "",
            debit_direction: str = "借",
            sequence: str | int | None = None,
            account_change_no: str | int | None = None,
            amount_range_min: str | int | float = 0.8,
            amount_range_max: str | int | float = 1.2,
            filter_amount: str | int | float = 999,
            pool_multiplier: str | int | float = 5,
            window_days: int = 14,
            max_hops: int = MAX_HOPS,
            max_rows: int = 100000,
            max_states: int = MAX_STATES,
            max_results: int = MAX_RESULTS,
            customer_account: str | None = None,
            amount: str | int | float | None = None,
            transaction_date: str | None = None,
            source: dict | None = None,
            recursion_limit: int | None = None,
    ):
        self.state = state
        self.db = db
        self.table = table
        self.source = dict(source) if source is not None else None
        # 默认由 max_hops 和 max_states 控制追踪规模。
        self.recursion_limit = maxsize if recursion_limit is None else recursion_limit
        local = self._text(local_account or customer_account)
        counterparty = self._text(counterparty_account)
        if not local or not counterparty:
            raise ValueError("local_account 和 counterparty_account 不能为空")
        if local == counterparty:
            raise ValueError("local_account 和 counterparty_account 不能相同")
        value = transfer_amount if transfer_amount is not None else amount
        if value is None:
            raise ValueError("transfer_amount 不能为空")
        transfer = self._require_number(value, "transfer_amount")
        if transfer <= 0:
            raise ValueError("transfer_amount 必须大于 0")
        try:
            day = date.fromisoformat(self._text(transfer_date or transaction_date))
        except ValueError as ex:
            raise ValueError("transfer_date 必须使用 YYYY-MM-DD 格式") from ex
        try:
            clock = time_type.fromisoformat(self._text(transaction_time))
        except ValueError as ex:
            raise ValueError("transaction_time 必须使用 HH:MM:SS 格式") from ex
        direction = self._direction(debit_direction)
        if direction is None:
            raise ValueError("debit_direction 必须是借、借方、贷、贷方或 D/C")
        low = self._require_number(amount_range_min, "amount_range_min")
        high = self._require_number(amount_range_max, "amount_range_max")
        if low < Decimal("0.5") or high > Decimal("2") or high < low:
            raise ValueError("amount_range_min/max 必须在 0.5 到 2 之间，且下限不大于上限")
        threshold = self._require_number(filter_amount, "filter_amount")
        if threshold < 0:
            raise ValueError("filter_amount 不能小于 0")
        multiplier = self._require_number(pool_multiplier, "pool_multiplier")
        if multiplier <= 0:
            raise ValueError("pool_multiplier 必须大于 0")
        self.local = local
        self.counterparty = counterparty
        self.amount = transfer
        self.day = day
        self.clock = clock
        self.direction = direction
        self.amount_min = low
        self.amount_max = high
        self.filter_amount = threshold
        self.pool_multiplier = multiplier
        self.sequence = sequence
        self.account_change_no = account_change_no
        # max_rows 是旧工具的兼容参数，追踪由跳数、状态数和业务规则限制。
        self.window_days = bounded_int(window_days, "window_days", 1, 3650)
        self.max_hops = bounded_int(max_hops, "max_hops", 1, self.MAX_HOPS)
        self.max_states = bounded_int(max_states, "max_states", 1, self.MAX_STATES)
        self.max_results = bounded_int(max_results, "max_results", 1, self.MAX_RESULTS)

    @staticmethod
    def _text(value) -> str:
        return str("" if value is None else value).strip()

    @classmethod
    def _number(cls, value) -> Decimal | None:
        """宽松解析数字，解析不出来返回 None（用于跳过脏数据）。"""
        text = cls._text(value)
        if not text:
            return None
        try:
            number = Decimal(text)
        except (InvalidOperation, ValueError, TypeError):
            return None
        return number if number.is_finite() else None

    @classmethod
    def _require_number(cls, value, name: str) -> Decimal:
        number = cls._number(value)
        if number is None:
            raise ValueError(f"{name} 必须是有效数字")
        return number

    @classmethod
    def _direction(cls, value) -> str | None:
        """借贷方向归一：debit = 客户账号付款，credit = 客户账号收款。"""
        text = cls._text(value)
        if text in DEBIT_VALUES or text.casefold() == "debit":
            return "debit"
        if text in CREDIT_VALUES or text.casefold() == "credit":
            return "credit"
        return None

    @classmethod
    def _moment(cls, date_value, time_value) -> datetime | None:
        """日期 + 时间合成 datetime；时间缺失时按 00:00:00。"""
        if isinstance(date_value, datetime):
            day = date_value.date()
        elif isinstance(date_value, date):
            day = date_value
        else:
            text = cls._text(date_value).replace("T", " ").split(" ")[0]
            try:
                day = date.fromisoformat(text)
            except ValueError:
                return None
        if isinstance(time_value, datetime):
            clock = time_value.time()
        elif isinstance(time_value, time_type):
            clock = time_value
        else:
            text = cls._text(time_value).replace("T", " ").split(" ")[-1]
            try:
                clock = time_type.fromisoformat(text)
            except ValueError:
                clock = time_type.min
        return datetime.combine(day, clock)

    @staticmethod
    def _refs(quote, mapping: dict) -> dict[str, str]:
        """SQL 里反复使用的列表达式（两侧账号、方向、日期、时间、金额）。"""

        def cast(key: str, kind: str = "VARCHAR") -> str:
            return f"CAST({quote(mapping[key])} AS {kind})"

        order = [quote(mapping["date"]), quote(mapping["time"])]
        for key in ("account_change", "sequence"):
            if mapping.get(key):
                order.append(quote(mapping[key]))
                break
        return {
            "customer": f"TRIM({cast('customer_account')})",
            "counterparty": f"TRIM({cast('counterparty_account')})",
            "direction": f"TRIM({cast('debit_direction')})",
            "date": cast("date"),
            "time": cast("time"),
            "amount": cast("amount", "DECIMAL(24, 2)"),
            "order": ", ".join(order),
        }

    @staticmethod
    def _selected_columns(mapping: dict, quote) -> list[str]:
        """SELECT 子句：统一产出工具内部使用的标准字段名。"""
        fields = (
            ("sequence", "sequence"),
            ("account_change", "account_change_no"),
            ("core_id", "core_id"),
            ("customer_account", "customer_account"),
            ("bank_name", "bank_name"),
            ("customer_name", "customer_name"),
            ("counterparty_account", "counterparty_account"),
            ("counterparty_name", "counterparty_name"),
            ("counterparty_bank_name", "counterparty_bank_name"),
            ("debit_direction", "debit_direction"),
            ("date", "transaction_date"),
            ("time", "transaction_time"),
            ("amount", "amount"),
            ("balance", "balance"),
            ("summary", "summary"),
            ("channel", "channel"),
        )
        return [
            f"{quote(mapping[key])} AS {quote(alias)}"
            if mapping.get(key)
            else f"CAST(NULL AS VARCHAR) AS {quote(alias)}"
            for key, alias in fields
        ]

    @staticmethod
    def _public_row(row: dict) -> dict:
        """对外输出的单行结构；方向相对当前账户，借表示这一手是转出。"""
        return {
            "sequence": row["sequence"],
            "core_id": row["core_id"],
            "from": row["sender"],
            "to": row["receiver"],
            "from_name": row["sender_name"],
            "from_bank": row["sender_bank"],
            "from_account": row["sender"],
            "to_name": row["receiver_name"],
            "to_bank": row["receiver_bank"],
            "to_account": row["receiver"],
            "debit_direction": "借" if row["outgoing"] else "贷",
            "time": row["ts"].isoformat(sep=" "),
            "amount": str(row["amount"]),
            "balance": None if row["balance"] is None else str(row["balance"]),
            "summary": row["summary"],
            "channel": row["channel"],
        }

    @classmethod
    def _collect(
            cls,
            node: _Node,
            rows: list[dict],
            matched: list[str],
            target: list[dict],
    ) -> None:
        """深度优先展开追踪树：一条路径 = 原始流水到某个末端的完整转出链。"""
        if not node.transfers:
            target.append({
                "rows": rows,
                "reason": node.reason,
                "time": node.mark or rows[-1]["ts"],
                "matched": matched,
            })
            return
        for child in node.transfers:
            cls._collect(
                child,
                [*rows, child.transfer],
                [*matched, child.incoming["receiver"]] if child.incoming else matched,
                target,
            )

    def _inspect_table(self, dao, info: dict, table: str) -> tuple[str, dict]:
        """解析表名并核对必需字段。"""
        schema, name = normalize_table_reference(name=table, schema=info.get("schema"))
        quote = dao.client.dialect.identifier_preparer.quote
        reference = ".".join(
            part for part in (quote(schema) if schema else None, quote(name)) if part
        )
        available = {
            str(column.get("name"))
            for column in sa.inspect(dao.client).get_columns(
                table_name=name, schema=schema,
            )
        }
        mapping = resolve_columns(available)
        missing = [key for key in REQUIRED_COLUMNS if key not in mapping]
        if missing:
            raise ValueError("数据表缺少追踪字段: " + ", ".join(missing))
        return reference, mapping

    def _select(
            self,
            trace: _Trace,
            conditions: list[str],
            params: dict,
            expanding: tuple[str, ...] = (),
    ) -> list[dict]:
        """执行一条流水查询，并把 SQL 文本记录到结果里。"""
        statement = sa.text(
            "SELECT "
            + ", ".join(trace.columns)
            + f" FROM {trace.reference} WHERE "
            + " AND ".join(conditions)
            + " ORDER BY "
            + trace.refs["order"]
        )
        if expanding:
            statement = statement.bindparams(
                *(sa.bindparam(name, expanding=True) for name in expanding)
            )
        trace.sql.append(str(statement))
        with trace.dao.connect() as conn:
            return [
                dict(row) for row in conn.execute(statement, params).mappings().all()
            ]

    def _initial_rows(self, trace: _Trace) -> list[dict]:
        """步骤1：查询用户输入的原始流水。"""
        refs = trace.refs
        params = {
            "local_account": self.local,
            "counterparty_account": self.counterparty,
            "direction_values": list(
                DEBIT_VALUES if self.direction == "debit" else CREDIT_VALUES
            ),
            "amount_lower": str(self.amount * self.amount_min),
            "amount_upper": str(self.amount * self.amount_max),
            "transaction_date": self.day.isoformat(),
        }
        conditions = [
            f"{refs['customer']} = :local_account",
            f"{refs['counterparty']} = :counterparty_account",
            f"{refs['direction']} IN :direction_values",
            f"{refs['amount']} >= :amount_lower",
            f"{refs['amount']} <= :amount_upper",
            f"{refs['date']} = :transaction_date",
        ]
        mapping = trace.mapping
        if self.sequence is not None and mapping.get("sequence"):
            conditions.append(f"{trace.quote(mapping['sequence'])} = :sequence")
            params["sequence"] = self.sequence
        if self.account_change_no is not None and mapping.get("account_change"):
            conditions.append(
                f"{trace.quote(mapping['account_change'])} = :account_change_no"
            )
            params["account_change_no"] = self.account_change_no
        return self._select(trace, conditions, params, ("direction_values",))

    def _incoming_rows(self, trace: _Trace, account: str, amount: Decimal, day: date) -> list[dict]:
        """步骤2：某账户的入账候选集，两侧命中都可，方向由借贷关系判断。"""
        refs = trace.refs
        params = {
            "account": account,
            "filter_amount": str(self.filter_amount),
            "amount_lower": str(amount * self.amount_min),
            "amount_upper": str(amount * self.amount_max),
            "transaction_date": day.isoformat(),
            "credit_values": list(CREDIT_VALUES),
            "debit_values": list(DEBIT_VALUES),
        }
        conditions = [
            f"(({refs['customer']} = :account AND {refs['direction']} IN :credit_values)"
            f" OR ({refs['counterparty']} = :account"
            f" AND {refs['direction']} IN :debit_values))",
            f"{refs['amount']} >= :filter_amount",
            f"{refs['amount']} >= :amount_lower",
            f"{refs['amount']} <= :amount_upper",
            f"{refs['date']} = :transaction_date",
        ]
        return self._select(trace, conditions, params, ("credit_values", "debit_values"))

    def _window_rows(self, trace: _Trace, account: str, start: datetime, end: datetime) -> list[dict]:
        """步骤4：查询当前账户在 [start, end] 窗口内的流水，两侧命中都可。"""
        refs = trace.refs
        params = {
            "account": account,
            "filter_amount": str(self.filter_amount),
            "start_date": start.date().isoformat(),
            "start_time": start.time().isoformat(),
            "end_date": end.date().isoformat(),
            "end_time": end.time().isoformat(),
        }
        conditions = [
            f"({refs['customer']} = :account OR {refs['counterparty']} = :account)",
            f"{refs['amount']} >= :filter_amount",
            f"(({refs['date']} > :start_date)"
            f" OR ({refs['date']} = :start_date AND {refs['time']} >= :start_time))",
            f"(({refs['date']} < :end_date)"
            f" OR ({refs['date']} = :end_date AND {refs['time']} <= :end_time))",
        ]
        return self._select(trace, conditions, params)

    def _locate(
            self,
            trace: _Trace,
            account: str,
            amount: Decimal,
            day: date,
            clock: time_type,
            *,
            skip: str = "",
            fallback: dict | None = None,
    ) -> dict | None:
        """步骤2：定位该账户的入账流水，当日优先，T+1 兜底。

        ``skip`` 是正在追踪的那笔转出流水，同一行不能既是转出又是它自己的入账，
        因此先排除它；若该账户在本表没有其它入账记录（例如外部商户号），
        则这笔转出本身即视为它的入账行，只是余额不可用。
        """
        for offset in (0, 1):
            picked = self._pick(
                self._incoming_rows(trace, account, amount, day + timedelta(days=offset)),
                account,
                clock,
                skip,
            )
            if picked is not None:
                return picked
        if fallback is None:
            return None
        receipt = dict(fallback)
        receipt["balance"] = None
        receipt["outgoing"] = False
        return receipt

    @classmethod
    def _pick(
            cls,
            rows: list[dict],
            account: str,
            clock: time_type,
            skip: str = "",
    ) -> dict | None:
        """定位规则：优先时间一致，其次晚于原始时间且最接近的一条。"""
        candidates = [
            row
            for row in (cls._normalize(raw, account) for raw in rows)
            if row is not None and row["id"] != skip
        ]
        if not candidates:
            return None
        exact = [row for row in candidates if row["ts"].time() == clock]
        if exact:
            return exact[0]
        later = [row for row in candidates if row["ts"].time() > clock]
        if later:
            return min(later, key=lambda row: row["ts"])
        return candidates[0]

    @classmethod
    def _normalize(cls, raw: dict, account: str) -> dict | None:
        """把一行流水归一化成一笔交易。

        付款方/收款方只由借贷关系决定：借 = 客户账号付款，贷 = 客户账号收款；
        相对当前账户是否有资金转出，即当前账户是否就是付款方。
        """
        owner = cls._text(raw.get("customer_account"))
        other = cls._text(raw.get("counterparty_account"))
        direction = cls._direction(raw.get("debit_direction"))
        amount = cls._number(raw.get("amount"))
        moment = cls._moment(raw.get("transaction_date"), raw.get("transaction_time"))
        if not owner or not other or owner == other:
            return None
        if direction is None or amount is None or moment is None:
            return None
        if direction == "debit":
            sender, receiver = owner, other
            sender_name = raw.get("customer_name")
            receiver_name = raw.get("counterparty_name")
            sender_bank = raw.get("bank_name")
            receiver_bank = raw.get("counterparty_bank_name")
        else:
            sender, receiver = other, owner
            sender_name = raw.get("counterparty_name")
            receiver_name = raw.get("customer_name")
            sender_bank = raw.get("counterparty_bank_name")
            receiver_bank = raw.get("bank_name")
        tracked = cls._text(account)
        sequence = cls._text(raw.get("sequence"))
        core_id = cls._text(raw.get("core_id"))
        return {
            "id": sequence
            or core_id
            or "|".join((owner, other, direction, moment.isoformat())),
            "sequence": sequence,
            "core_id": core_id,
            "sender": sender,
            "receiver": receiver,
            "sender_name": cls._text(sender_name),
            "receiver_name": cls._text(receiver_name),
            "sender_bank": cls._text(sender_bank),
            "receiver_bank": cls._text(receiver_bank),
            "outgoing": sender == tracked,
            "direction": direction,
            # 账户余额属于记账方（客户账号），只有当前账户就是记账方时才能使用。
            "balance": cls._number(raw.get("balance")) if owner == tracked else None,
            "ts": moment,
            "amount": amount,
            "summary": cls._text(raw.get("summary")),
            "channel": cls._text(raw.get("channel")),
        }

    @classmethod
    def _empty_result(
            cls,
            parameters: dict,
            sql: list[str],
            warnings: list[str],
            initial: dict | None = None,
    ) -> dict:
        return {
            "status": "empty",
            "complete": True,
            "initial": cls._public_row(initial) if initial else None,
            "paths": [],
            "summary": {
                "path_count": 0,
                "displayed_path_count": 0,
                "state_count": 0,
                "return_path_count": 0,
            },
            "parameters": parameters,
            "sql": sql,
            "warnings": list(dict.fromkeys(warnings)),
        }

    def _parameters(self) -> dict:
        return {
            "db": self.db,
            "table": self.table,
            "local_account": self.local,
            "counterparty_account": self.counterparty,
            "debit_direction": self.direction,
            "transfer_amount": str(self.amount),
            "transfer_date": self.day.isoformat(),
            "transaction_time": self.clock.isoformat(),
            "sequence": self.sequence,
            "account_change_no": self.account_change_no,
            "amount_range_min": str(self.amount_min),
            "amount_range_max": str(self.amount_max),
            "filter_amount": str(self.filter_amount),
            "pool_multiplier": str(self.pool_multiplier),
            "window_days": self.window_days,
            "max_hops": self.max_hops,
        }

    def _prepare_trace(
            self,
            state: BankFlowTraceState,
            runtime: Runtime[_TraceContext],
    ) -> dict:
        dao = runtime.context["dao"]
        reference, mapping = self._inspect_table(
            dao, {"schema": runtime.context["schema"]}, self.table,
        )
        quote = dao.client.dialect.identifier_preparer.quote
        return {"trace": _Trace(
            dao=dao,
            reference=reference,
            mapping=mapping,
            columns=self._selected_columns(mapping, quote),
            refs=self._refs(quote, mapping),
        )}

    def _source_transaction(self, state: BankFlowTraceState) -> Command[Literal["locate", "finish"]]:
        initial = self._pick(self._initial_rows(state["trace"]), self.local, self.clock)
        if initial is None:
            return Command(update={"initial": None}, goto="finish")
        root = _Node(initial)
        return Command(
            update={
                "initial": initial,
                "root": root,
                "scan": _Scan(root, 1, initial["ts"]),
                "pending": [],
            },
            goto="locate",
        )

    def _incoming_transaction(self, state: BankFlowTraceState) -> Command[Literal["pool", "expand", "finish"]]:
        scan = state["scan"]
        transfer = scan.node.transfer
        incoming = self._locate(
            state["trace"],
            transfer["receiver"],
            transfer["amount"],
            transfer["ts"].date(),
            transfer["ts"].time(),
            skip=transfer["id"],
            fallback=transfer if scan.depth > 1 else None,
        )
        scan.node.incoming = incoming
        if incoming is None:
            return Command(update={"incoming": None}, goto="finish" if scan.depth == 1 else "expand")
        return Command(update={"incoming": incoming}, goto="pool")

    def _check_pool(self, state: BankFlowTraceState) -> Command[Literal["window", "expand"]]:
        scan = state["scan"]
        incoming = state["incoming"]
        scan.pool = incoming["balance"] or Decimal(0)
        if scan.pool >= incoming["amount"] * self.pool_multiplier:
            scan.node.reason = REASON_POOL
            scan.node.mark = incoming["ts"]
            return Command(update={"scan": scan}, goto="expand")
        if scan.depth >= self.max_hops:
            scan.node.reason = REASON_MAX_HOPS
            return Command(update={"scan": scan}, goto="expand")
        scan.cursor = incoming["ts"]
        scan.seen.add(incoming["id"])
        return Command(update={"scan": scan}, goto="window")

    def _scan_window(self, state: BankFlowTraceState) -> Command[Literal["judge", "expand"]]:
        trace = state["trace"]
        scan = state["scan"]
        if trace.states >= self.max_states:
            scan.node.reason = REASON_MAX_STATES
            trace.limited = True
            for child in scan.node.transfers:
                child.reason = REASON_MAX_STATES
            return Command(update={"rows": []}, goto="expand")
        trace.states += 1
        end = scan.cursor + timedelta(days=self.window_days)
        rows = self._window_rows(trace, state["incoming"]["receiver"], scan.cursor, end)
        if not rows:
            scan.node.reason = REASON_NO_MORE
            return Command(update={"rows": []}, goto="expand")
        return Command(update={"rows": rows, "window_end": end}, goto="judge")

    def _judge_window(self, state: BankFlowTraceState) -> Command[Literal["window", "expand"]]:
        scan = state["scan"]
        incoming = state["incoming"]
        seed = incoming["amount"]
        for raw in state["rows"]:
            row = self._normalize(raw, incoming["receiver"])
            if row is None or row["id"] in scan.seen or row["ts"] < scan.cursor:
                continue
            scan.seen.add(row["id"])
            if row["outgoing"]:
                scan.node.transfers.append(_Node(row))
                scan.spent += row["amount"]
                if scan.spent > seed * Decimal("1.2"):
                    scan.node.reason = REASON_OUT_LIMIT
                    scan.node.mark = row["ts"]
                    return Command(update={"rows": []}, goto="expand")
            else:
                scan.pool += row["amount"]
                if scan.pool >= seed * self.pool_multiplier:
                    scan.node.reason = REASON_POOL
                    scan.node.mark = row["ts"]
                    return Command(update={"rows": []}, goto="expand")
        scan.cursor = state["window_end"]
        return Command(update={"rows": []}, goto="window")

    def _expand_transfers(self, state: BankFlowTraceState) -> Command[Literal["locate", "collect"]]:
        scan = state["scan"]
        pending = state["pending"]
        if scan.node.reason != REASON_MAX_STATES:
            # 逆序压栈，保持原来逐笔展开的深度优先顺序。
            pending.extend((child, scan.depth + 1) for child in reversed(scan.node.transfers))
        if not pending:
            return Command(update={"pending": pending}, goto="collect")
        node, depth = pending.pop()
        return Command(
            update={"pending": pending, "scan": _Scan(node, depth, node.transfer["ts"])},
            goto="locate",
        )

    def _collect_paths(self, state: BankFlowTraceState) -> dict:
        root = state["root"]
        paths = []
        self._collect(root, [root.transfer], [root.incoming["receiver"]], paths)
        return {"paths": paths}

    def _finish(self, state: BankFlowTraceState) -> dict:
        parameters = self._parameters()
        trace = state["trace"]
        initial = state["initial"]
        if initial is None:
            return {"result": self._empty_result(parameters, trace.sql, [WARNING_NO_RECORD])}
        if state["root"].incoming is None:
            result = self._empty_result(parameters, trace.sql, [WARNING_NO_INCOMING], initial)
            return {"result": result}

        found = state["paths"]
        ordered = sorted(found, key=lambda item: (item["time"], item["rows"][-1]["id"]))
        paths = [
            {
                "path_id": f"P-{index:03d}",
                "termination_reason": item["reason"],
                "termination_time": item["time"].isoformat(sep=" "),
                "rows": [self._public_row(row) for row in item["rows"]],
                "_matched_accounts": sorted(set(item["matched"])),
            }
            for index, item in enumerate(ordered[:self.max_results], start=1)
        ]
        warnings = []
        if trace.limited:
            warnings.append(f"路径状态达到 max_states={self.max_states}，结果可能不完整")
        if len(found) > self.max_results:
            warnings.append(f"路径共 {len(found)} 条，仅展示前 {self.max_results} 条")
        result = {
            "status": "partial" if warnings else "ok",
            "complete": not warnings,
            "initial": self._public_row(initial),
            "paths": paths,
            "summary": {
                "path_count": len(found),
                "displayed_path_count": len(paths),
                "state_count": trace.states,
                "return_path_count": sum(
                    1 for path in paths if path["rows"][-1]["to_account"] == initial["sender"]
                ),
            },
            "parameters": parameters,
            "sql": list(trace.sql),
            "warnings": warnings,
        }
        return {"result": result}

    def _build(self):
        graph = StateGraph(BankFlowTraceState, context_schema=_TraceContext)
        graph.add_node("inspect", self._prepare_trace)
        graph.add_node("source", self._source_transaction)
        graph.add_node("locate", self._incoming_transaction)
        graph.add_node("pool", self._check_pool)
        graph.add_node("window", self._scan_window)
        graph.add_node("judge", self._judge_window)
        graph.add_node("expand", self._expand_transfers)
        graph.add_node("collect", self._collect_paths)
        graph.add_node("finish", self._finish)
        graph.add_edge(START, "inspect")
        graph.add_edge("inspect", "source")
        graph.add_edge("collect", "finish")
        graph.add_edge("finish", END)
        return graph.compile()

    def stream(self):
        graph = self._build()
        with database(self.state, self.db, self.source) as (dao, info):
            for event in graph.stream(
                    {},
                    config={"recursion_limit": self.recursion_limit},
                    context={"dao": dao, "schema": info.get("schema")},
                    stream_mode="updates",
            ):
                node, values = next(iter(event.items()))
                public_values = {
                    key: values[key]
                    for key in ("initial", "incoming", "paths", "result")
                    if key in values
                }
                yield {"type": "node", "node": node, "values": public_values}

    def run(self) -> dict:
        result = None
        for event in self.stream():
            if event["node"] == "finish":
                result = event["values"]["result"]
        if result is None:
            raise RuntimeError("资金追踪未生成结果")
        return result
