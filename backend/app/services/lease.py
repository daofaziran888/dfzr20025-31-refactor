"""租约管理领域服务：到期处理、续约逻辑、关联派发。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class LeaseService(BaseModuleService):
    MODULE = "lease"
    ENTITY = "租约记录"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["任务编号", "租约时长", "领取时间", "到期时间", "领取端", "是否续约", "状态"]
    REQUIRED_FIELDS = ["任务编号", "租约时长", "领取时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交租约记录": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 租约台账不声明唯一业务键，同任务可多次登记，字段入库走共同骨架。
    NATURAL_KEY = None

    def validate_values(self, values: dict[str, Any]) -> list[str]:
        errors = []
        task_no = str(values.get("任务编号", ""))
        if not re.match(r"^DISP-[A-Z]+-\d{6}$", task_no):
            errors.append("任务编号格式应为DISP-类型-6位数字")
        lease_dur = str(values.get("租约时长", ""))
        if lease_dur and not re.search(r"\d+", lease_dur):
            errors.append("租约时长需包含数值")
        return errors

    def check_expired_leases(self) -> list[dict[str, Any]]:
        """检查所有到期的租约。"""
        rows = store.rows(self.MODULE)
        now_str = "2026-11-15"  # 当前日期模拟
        expired = [
            row for row in rows
            if str(row.get("到期时间", "")) and str(row.get("到期时间", "")) < now_str
            and str(row.get("状态", "")) == "已确认"
        ]
        return expired

    def auto_release_expired(self) -> dict[str, Any]:
        """自动释放到期租约。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            released = 0
            for row in rows:
                if str(row.get("状态", "")) == "已确认" and self._is_expired(row):
                    row["状态"] = "已到期"
                    row["abnormal"] = True
                    row["pending"] = True
                    released += 1
            return {"released_count": released}

    @staticmethod
    def _is_expired(row: dict[str, Any]) -> bool:
        expire_str = str(row.get("到期时间", ""))
        try:
            expire_date = datetime.strptime(expire_str[:10], "%Y-%m-%d")
            return expire_date < datetime(2026, 11, 15)
        except ValueError:
            return False
