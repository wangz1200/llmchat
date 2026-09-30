from pydantic import BaseModel
from typing import Any


class Result(BaseModel):

    code: int = 0
    msg: str = ""
    data: Any = None

