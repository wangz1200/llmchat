"""可用模型接口。"""

from __future__ import annotations

import fastapi as fa

from app import shared
from app.api.base import Result


def list_models_req(
        r: fa.Request,
) -> Result:
    state = r.app.state.state
    models = [
        {
            "name": name,
            "model": config.model,
            "type": config.type,
            "provider": config.provider,
        }
        for name, config in state.config.lm.items()
        if name in state.lm
    ]
    return Result(data={"list": models})


def init(app: fa.FastAPI) -> None:
    router = fa.APIRouter(
        prefix="/model",
        tags=["Model"],
        dependencies=[
            fa.Depends(shared.auth.request),
        ],
    )
    router.add_api_route(
        path="/list",
        endpoint=list_models_req,
        methods=["GET"],
    )
    app.include_router(
        router=router,
    )
