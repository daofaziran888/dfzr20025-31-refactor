"""开采方案领域服务：提交确认须凭有效签收核对实际登记矿区。

收拢期间按原编号提交确认只能引用已经成功登记的矿区记录：
- 有效签收指向的矿区仍登记在册 → 继续核验并独立留回执；
- 签收已随矿区撤回失效，或矿区已撤回 → 挂起补证，新申请不能借原签收通过；
- 重复提交确认只回放原回执，不再签一次。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class PlanService(BaseModuleService):
    MODULE = "plan"
    ENTITY = "开采方案"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["矿区编号", "方案编号", "开采方式", "设计产能", "设计年限", "编制单位", "审核状态"]
    REQUIRED_FIELDS = ["矿区编号", "方案编号", "开采方式"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交开采方案": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    NATURAL_KEY = "方案编号"

    def duplicate_message(self, key_value) -> str:
        return f"方案编号 {key_value} 已存在"

    def _run_action(self, entry_id: int, action: str):
        if action != "提交确认":
            return super()._run_action(entry_id, action)
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 先核对当前签收与矿区状态：撤回导致原签收失效时，在途方案也只能
        # 补证后再次办理，新申请更不能借原签收通过。
        blocker = self._confirmation_blocker(entry)
        if blocker is not None:
            return None, blocker

        from app.services.plan_receipt import PlanReceiptService
        receipts = PlanReceiptService()
        existing = receipts.find_by_plan(entry["方案编号"])
        if existing is not None:
            # 核对仍有效时，重复请求不再签一次：回放独立留痕的原回执。
            return entry, f"方案确认回执 {existing['回执号']} 已存在，重复请求不再签发"

        entry["status"] = "待确认"
        entry["pending"] = True
        entry["abnormal"] = False
        receipt, _created = receipts.record_confirmation(
            plan_no=entry["方案编号"],
            zone_no=entry["矿区编号"],
            confirmed_at="2026-11-15",
            basis=f"材料签收 {entry['方案编号']} 与矿区登记回执核对一致",
        )
        return entry, f"开采方案已提交确认，回执 {receipt['回执号']}"

    def _confirmation_blocker(self, entry) -> str | None:
        from app.services.signoff import SignoffService
        signoff = SignoffService().active_signoff(entry["方案编号"])
        if signoff is None:
            return "缺少有效材料签收，无法核对矿区，请补证后再次办理"
        if signoff.get("矿区编号") != entry.get("矿区编号"):
            return "签收矿区与方案矿区编号不一致，无法核验"
        zone = next(
            (row for row in store.rows("zone")
             if row.get("矿区编号") == entry.get("矿区编号")),
            None,
        )
        if zone is None:
            return "矿区尚未成功登记，提交确认只能引用已登记记录"
        if zone.get("status") == "已撤回":
            return "矿区登记已撤回，原签收失效，需补证后再次办理"
        if str(zone.get("id")) != str(signoff.get("登记号")):
            return "材料签收登记号与矿区登记回执不一致，无法核验"
        return None
