"""开采方案确认回执台账：方案提交确认的结果独立留痕。

回执只由方案服务在核对通过后写入，重复的提交确认请求回放原回执，不会再
签发一份新回执。该台账仅供内部核验，不开放独立登记入口。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class PlanReceiptService(BaseModuleService):
    MODULE = "plan_receipt"
    ENTITY = "方案确认回执"
    LIST_FIELDS = ["方案编号", "矿区编号", "回执号", "确认时间", "确认依据"]
    REQUIRED_FIELDS = ["方案编号", "矿区编号", "回执号", "确认时间", "确认依据"]
    STATUS_ORDER = ["已留痕"]
    ACTION_RULES: dict[str, str] = {}
    NATURAL_KEY = "方案编号"

    def find_by_plan(self, plan_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(self.MODULE)
             if row.get("方案编号") == plan_no),
            None,
        )

    def record_confirmation(
        self, plan_no: str, zone_no: str, confirmed_at: str, basis: str
    ) -> tuple[dict[str, Any], bool]:
        """在方案服务的当前写事务内附写回执；(回执, 是否为本次新签)。"""
        rows = store.rows(self.MODULE)
        existing = self.find_by_plan(plan_no)
        if existing is not None:
            return existing, False
        receipt = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "方案编号": plan_no,
            "矿区编号": zone_no,
            "回执号": f"RCPT-PLAN-{max((int(row.get('id', 0)) for row in rows), default=0) + 1:04d}",
            "确认时间": confirmed_at,
            "确认依据": basis,
            "status": "已留痕",
            "pending": False,
            "abnormal": False,
        }
        rows.append(receipt)
        store.persist(self.MODULE, rows)
        return receipt, True
