from __future__ import annotations

import json
from typing import Any


def build_message(
        data: dict[str, Any],
        **extra: Any,
) -> str:
    return json.dumps(
        {
            **data,
            **extra,
        },
        ensure_ascii=False,
    )
