from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import date, datetime, time as time_type
from decimal import Decimal, InvalidOperation

import httpx
import sqlalchemy as sa

from app import shared
from app.state import State


COLUMN_CANDIDATES = {
    "customer_account": ("customer_account_no", "客户账号"),
    "counterparty_account": ("counterparty_account_no", "对方账号"),
    "debit_direction": (
        "debit_direction",
        "借贷方向代码",
        "debit_credit_code",
    ),
    "amount": ("transaction_amount", "交易金额"),
    "date": ("transaction_date", "交易日期"),
    "time": ("transaction_time", "交易时间"),
    "sequence": ("sequence", "序号"),
    "account_change": ("account_change_no", "账户变更序号"),
    "core_id": ("core_transaction_id", "核心交易流水号"),
    "customer_name": ("customer_name", "客户名称"),
    "bank_name": ("bank_name", "本方银行名称"),
    "counterparty_name": ("counterparty_name", "对方账户名称"),
    "counterparty_bank_name": (
        "counterparty_bank_name",
        "对方交易行名",
        "对方交易行名称",
    ),
    "balance": ("balance", "账户余额"),
    "remark": ("remark", "转账附言", "交易附言", "附言"),
    "summary": ("summary", "交易摘要描述", "交易摘要"),
    "channel": ("channel", "交易渠道", "交易方式"),
}
# 借/D 表示客户账号向对方账号付款；贷/C 表示对方账号向客户账号付款。
DEBIT_DIRECTION_VALUES = frozenset({"借", "借方", "D", "d"})
CREDIT_DIRECTION_VALUES = frozenset({"贷", "贷方", "C", "c"})



def normalize_direction(value) -> str | None:
    value = str(value or "").strip()
    if value.casefold() in {"debit", "out", "outflow"}:
        return "debit"
    if value.casefold() in {"credit", "in", "inflow"}:
        return "credit"
    if value in DEBIT_DIRECTION_VALUES:
        return "debit"
    if value in CREDIT_DIRECTION_VALUES:
        return "credit"
    return None


def effective_flow(row: dict) -> dict | None:
    """按借贷方向把标准表原始两端转换为有效付款方/收款方。"""
    customer = clean_account(row.get("customer_account"))
    counterparty = clean_account(row.get("counterparty_account"))
    direction = normalize_direction(row.get("debit_direction"))
    if not customer or not counterparty or direction is None:
        return None
    if direction == "debit":
        sender, receiver = customer, counterparty
        sender_name, receiver_name = row.get("customer_name"), row.get("counterparty_name")
        sender_bank, receiver_bank = row.get("bank_name"), row.get("counterparty_bank_name")
    else:
        sender, receiver = counterparty, customer
        sender_name, receiver_name = row.get("counterparty_name"), row.get("customer_name")
        sender_bank, receiver_bank = row.get("counterparty_bank_name"), row.get("bank_name")
    return {
        "sender": sender,
        "receiver": receiver,
        "sender_name": str(sender_name or "").strip(),
        "receiver_name": str(receiver_name or "").strip(),
        "sender_bank": str(sender_bank or "").strip(),
        "receiver_bank": str(receiver_bank or "").strip(),
        "direction": direction,
    }


def resolve_columns(available: set[str]) -> dict[str, str]:
    folded = {column.casefold(): column for column in available}
    mapping = {}
    for key, candidates in COLUMN_CANDIDATES.items():
        for candidate in candidates:
            if candidate in available:
                mapping[key] = candidate
                break
            if candidate.casefold() in folded:
                mapping[key] = folded[candidate.casefold()]
                break
    return mapping


def table_reference(engine, schema: str | None, table: str) -> str:
    quote = engine.dialect.identifier_preparer.quote
    return ".".join(
        value
        for value in (quote(schema) if schema else None, quote(table))
        if value
    )


def parse_datetime(value, name: str) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip().replace("T", " ")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as ex:
        raise ValueError(
            f"{name} 必须使用 YYYY-MM-DD HH:MM:SS 格式"
        ) from ex
    return parsed


def combine_datetime(date_value, time_value) -> datetime | None:
    if date_value is None:
        return None
    if isinstance(date_value, datetime):
        base = date_value
        if isinstance(time_value, time_type):
            return datetime.combine(base.date(), time_value)
        return base
    if isinstance(date_value, date):
        if isinstance(time_value, time_type):
            return datetime.combine(date_value, time_value)
        if isinstance(time_value, datetime):
            return datetime.combine(date_value, time_value.time())
        return datetime.combine(date_value, time_type.min)
    text = str(date_value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(
            text + (f" {time_value}" if time_value else "")
        )
    except ValueError:
        return None


def clean_account(value) -> str | None:
    text = str(value or "").strip()
    return text or None


def decimal(value, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as ex:
        raise ValueError(f"{name} 必须是有效数字") from ex
    if not result.is_finite():
        raise ValueError(f"{name} 必须是有限数字")
    return result


def positive_int(value, name: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as ex:
        raise ValueError(f"{name} 必须是整数") from ex
    if result <= 0:
        raise ValueError(f"{name} 必须大于 0")
    return result


def bounded_int(value, name: str, minimum: int, maximum: int) -> int:
    result = positive_int(value, name)
    if result < minimum or result > maximum:
        raise ValueError(f"{name} 必须在 {minimum} 到 {maximum} 之间")
    return result


def normalize_table_reference(
        name: str,
        schema: str | None,
) -> tuple[str | None, str]:
    """解析表名，限定在数据源配置的 schema 内。"""
    table_reference = str(name).strip()
    configured_schema = str(schema).strip() if schema else None
    parts = [part.strip() for part in table_reference.split(".")]

    if len(parts) == 1:
        table_name = parts[0]
        if not table_name:
            raise ValueError("数据表名不能为空")
        return configured_schema, table_name

    if len(parts) != 2 or not all(parts):
        raise ValueError(
            "数据表名格式错误，只支持 `table` 或 `schema.table` 两段式名称"
        )

    qualified_schema, table_name = parts
    if (
            configured_schema
            and qualified_schema.casefold() != configured_schema.casefold()
    ):
        raise ValueError(
            f"表名 schema `{qualified_schema}` 与数据源 schema `"
            f"{configured_schema}` 不一致"
        )
    return configured_schema or qualified_schema, table_name


def _source_info(state: State, db: int | str) -> dict:
    url = state.config.domain.db_url if state.config is not None else ""
    if not url:
        raise ValueError("请配置 domain.db_url 或传入 source")
    response = httpx.get(url, params={"id": db}, timeout=30)
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise ValueError("数据源接口返回格式错误")
    if str(body.get("code")) != "200":
        raise ValueError(str(body.get("msg") or "数据源查询失败"))
    info = body.get("data")
    if not isinstance(info, dict):
        raise ValueError("数据源接口未返回连接信息")
    return info


def _create_dao(info: dict, default_type: str):
    for key in ("host", "port", "user", "password", "name"):
        if key not in info:
            raise ValueError(f"数据源连接信息缺少字段: {key}")
    driver = str(info.get("driver") or "").strip().lower()
    kind = str(info.get("type") or default_type).strip().lower()
    if kind in {"kingbase", "kingbasees"}:
        dao_class = shared.db.Kingbase
    elif kind in {"postgresql", "postgres"}:
        dao_class = shared.db.Postgres
    else:
        raise ValueError(f"银行流水数据源不支持该数据库类型: {kind}")
    if driver in {"", "kingbase", "kingbasees", "postgres", "postgresql"}:
        driver = "postgresql+psycopg2"
    if not driver.startswith("postgresql+"):
        raise ValueError(f"银行流水数据源不支持该数据库驱动: {driver}")
    dao = dao_class(
        host=info["host"],
        port=int(info["port"]),
        user=info["user"],
        password=info["password"],
        name=info["name"],
        driver=driver,
        schema=info.get("schema"),
        connect_args={"connect_timeout": 5},
        ssl_args={"sslmode": info["ssl_mode"]} if info.get("ssl_mode") else {},
    )
    try:
        with dao.connect() as conn:
            conn.execute(sa.text("SELECT 1"))
    except Exception:
        dao.client.dispose()
        raise
    return dao


@contextmanager
def database(state: State, db: int | str, source: dict | None):
    """按数据源 ID 或显式连接配置建立连接，分析结束后释放连接池。"""
    for attempt in range(1, 4):
        try:
            if source is None:
                info = _source_info(state, db)
                default_type = "kingbase"
            else:
                info = source
                default_type = str(info.get("driver") or "postgresql").split("+", 1)[0]
            dao = _create_dao(info, default_type)
        except (httpx.TransportError, sa.exc.OperationalError):
            if attempt == 3:
                raise
            time.sleep(0.2 * attempt)
        else:
            break

    try:
        yield dao, info
    finally:
        dao.client.dispose()
