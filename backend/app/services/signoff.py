"""材料签收台账：开采方案经办按原登记号签收矿区材料。

签收只在矿区仍然有效（未撤回）时成立；矿区撤回登记后，相关有效签收统一
失效。方案提交确认只能引用当前仍有效的签收，撤回后的新申请不能借原签收
通过。同一方案对同一份材料重复请求只回放原签收，不会再签一次。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SignoffService(BaseModuleService):
    MODULE = "signoff"
    ENTITY = "材料签收"
    LIST_FIELDS = ["方案编号", "矿区编号", "登记号", "材料清单", "经办人", "签收时间"]
    REQUIRED_FIELDS = ["方案编号", "矿区编号", "登记号", "经办人", "签收时间"]
    STATUS_ORDER = ["有效", "已失效"]
    ACTION_RULES = {"撤回签收": "已失效"}
    NEGATIVE_ACTIONS = ["撤回签收"]
    NATURAL_KEY = "方案编号"

    def register(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str], list[str], bool]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing, [], False
        rows = store.rows(self.MODULE)
        # 仅有效签收参与同号重投：撤回后按同方案号重新签收应产生新签收。
        active = next(
            (row for row in rows
             if row.get("方案编号") == values.get("方案编号") and row.get("status") == "有效"),
            None,
        )
        if active is not None:
            if self._same_payload(active, values):
                return active, [], [], True
            return None, [], [f"方案编号 {values.get('方案编号')} 已有有效签收"], False

        zone = next(
            (row for row in store.rows("zone")
             if row.get("矿区编号") == values.get("矿区编号")),
            None,
        )
        if zone is None:
            return None, [], [f"矿区编号 {values.get('矿区编号')} 尚未登记，无法签收"], False
        if zone.get("status") == "已撤回":
            return None, [], ["矿区登记已撤回，原材料签收不再有效，请补证后重新办理"], False
        if str(zone.get("id")) != str(values.get("登记号")):
            return None, [], [
                f"登记号 {values.get('登记号')} 与已登记矿区 {values.get('矿区编号')} 的回执不一致"
            ], False

        entry = self._build_entry(rows, values)
        entry["status"] = "有效"
        entry["pending"] = False
        rows.append(entry)
        return entry, [], [], False

    def invalidate_for_zone(self, zone_no: str) -> int:
        """矿区撤回登记后级联失效其全部有效签收。"""
        rows = store.rows(self.MODULE)
        changed = 0
        for row in rows:
            if row.get("矿区编号") == zone_no and row.get("status") == "有效":
                row["status"] = "已失效"
                row["abnormal"] = True
                changed += 1
        if changed:
            store.persist(self.MODULE, rows)
        return changed

    def active_signoff(self, plan_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(self.MODULE)
             if row.get("方案编号") == plan_no and row.get("status") == "有效"),
            None,
        )
