"""Typed intake endpoints used by dispatch clients; OpenAPI includes each module's fields."""

from fastapi import APIRouter
from app.intake_fields import PAYLOADS
from app.registration import intake_response
from app.schemas import ActionResult
from app.services import service_for

router = APIRouter(prefix="/api/intake", tags=["资料登记"])


def register(module, model):
    service = service_for(module)

    def register_entry(payload: model) -> ActionResult:
        # 既有约定保持不变：缺项/校验失败 422，detail 为 {"missing": [...]}；成功 201。
        # 回执翻译收拢到共同入库边界，入口不再各写一遍。
        return intake_response(
            module, payload.model_dump(by_alias=True, exclude_none=True)
        )

    router.add_api_route(
        "/" + module,
        register_entry,
        methods=["POST"],
        status_code=201,
        response_model=ActionResult,
        name=f"intake_{module}",
        summary=f"登记{service.ENTITY}",
    )


for module_key, payload_model in PAYLOADS.items():
    register(module_key, payload_model)
