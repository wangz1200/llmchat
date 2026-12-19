from app.state import State


class DbAgent:

    def __init__(
            self,
            state: State,
    ):
        self.state = state