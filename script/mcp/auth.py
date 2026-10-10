from contextvars import ContextVar, Token


_authorization: ContextVar[str] = ContextVar("mcp_authorization", default="")


def get_authorization() -> str:
    return _authorization.get()


def set_authorization(value: str) -> Token:
    return _authorization.set(value)


def reset_authorization(token: Token) -> None:
    _authorization.reset(token)
