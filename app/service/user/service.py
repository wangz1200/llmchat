from __future__ import annotations

from app.state import State
from .base import *


class UserService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: UserStore | None = None
        self.update_user_password: UpdateUserPassword | None = None
        self.ensure_default_admin: EnsureDefaultAdmin | None = None
        if state is not None:
            self.init(
                state=state,
            )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = UserStore(
            state=self.state,
        )
        self.update_user_password = UpdateUserPassword(
            state=self.state,
        )
        self.ensure_default_admin = EnsureDefaultAdmin(
            state=self.state,
        )
        self.ensure_default_admin()


__all__ = (
    "UserService",
)
