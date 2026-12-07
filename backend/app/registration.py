"""登记共同入库边界。

两个登记入口（类型化 ``POST /api/intake/{module}`` 与通用资源
``POST /api/{module}``）共用同一套记录处理：模块校验、缺项判定、同号重投
回放与字段入库都在各自服务的同一写事务内完成。入口层只保留各自已经约定
的 HTTP 状态与消息结构，不在入口里再翻译一遍回执。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException

from app.schemas import ActionResult
from app.services import service_for
from app.store import store


@dataclass
class RegistrationResult:
    """共同边界的中立结果，由两个入口各自翻译成约定回执。"""

    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    missing: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    replayed: bool = False

    def as_action_result(self) -> ActionResult:
        return ActionResult(ok=self.ok, message=self.message, entry=self.entry)


def register(module: str, values: dict[str, Any]) -> RegistrationResult:
    """在模块服务的写事务内完成一次登记，入口不直接接触台账。"""
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    with store.edit(module):
        entry, missing, issues, replayed = service.register(values)
    if entry is None:
        # 各模块旧行为：返回的问题清单原样交给入口，由入口决定 HTTP 形态。
        return RegistrationResult(
            ok=False,
            message=f"缺少必填字段：{'、'.join(missing)}" if missing else "；".join(issues),
            missing=missing,
            issues=issues,
        )
    describe = getattr(service, "describe_result", None)
    message = describe(entry) if callable(describe) else service.registration_message(replayed)
    return RegistrationResult(
        ok=True, message=message, entry=entry, replayed=replayed
    )


def intake_response(module: str, values: dict[str, Any]) -> ActionResult:
    """类型化登记入口的既有约定：缺项 422 且 detail 为 {"missing": [...]}。"""
    result = register(module, values)
    if not result.ok:
        raise HTTPException(422, detail={"missing": result.missing or result.issues})
    return result.as_action_result()


def resource_response(module: str, values: dict[str, Any]) -> ActionResult:
    """通用资源登记入口的既有约定：始终 200，失败为 ok=false 的 ActionResult。"""
    result = register(module, values)
    return result.as_action_result()
