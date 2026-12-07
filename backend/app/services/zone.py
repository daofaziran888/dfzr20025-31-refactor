"""矿区登记领域服务：业务校验、许可证格式验证与撤回级联。"""
from __future__ import annotations

import re
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ZoneService(BaseModuleService):
    MODULE = "zone"
    ENTITY = "矿区"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["矿区编号", "矿区名称", "矿种", "矿区面积", "所在地区", "许可证号", "负责人"]
    REQUIRED_FIELDS = ["矿区编号", "矿区名称", "矿种"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交矿区": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    NATURAL_KEY = "矿区编号"

    def validate_values(self, values: dict[str, Any]) -> list[str]:
        errors = []
        # 矿区编号格式: ZONE-XX-NNN
        zone_no = str(values.get("矿区编号", ""))
        if not re.match(r"^ZONE-[A-Z]{2,4}-\d{3}$", zone_no):
            errors.append("矿区编号需为ZONE-地区-数字格式（如ZONE-SX-001）")
        # 矿区面积为正数
        area = str(values.get("矿区面积", ""))
        if area:
            area_num = re.search(r"[\d.]+", area)
            if area_num and float(area_num.group()) <= 0:
                errors.append("矿区面积必须大于0")
        # 许可证号格式
        lic = str(values.get("许可证号", ""))
        if lic and not re.match(r"^C\d{13}$", lic):
            errors.append("许可证号需为C开头加13位数字")
        return errors

    def duplicate_message(self, key_value: Any) -> str:
        return f"矿区编号 {key_value} 已存在"

    def run_action(self, entry_id: int, action: str):
        # 撤回登记先在矿区事务内落定，事务提交后再级联失效签收，
        # 避免两个写事务在同一 SQLite 连接上互斥。
        with store.edit(self.MODULE):
            entry, message = self._run_action(entry_id, action)
        if entry is not None and action == "撤回记录":
            from app.services.signoff import SignoffService
            SignoffService().invalidate_for_zone(entry.get("矿区编号"))
        return entry, message
