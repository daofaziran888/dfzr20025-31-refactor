"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None
    # 业务自然键字段：登记同号在同一写事务内判重；None 表示该台账不做唯一约束。
    NATURAL_KEY: str | None = None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """兼容旧签名：返回 (entry, 问题清单)。问题清单对缺项与业务校验不做区分。"""
        with store.edit(self.MODULE):
            entry, missing, issues, _replayed = self.register(values)
        return entry, missing or issues

    def register(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str], list[str], bool]:
        """共同入库边界调用的登记骨架，必须运行在 store.edit 事务内。"""
        issues = self.validate_values(values)
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if issues or missing:
            return None, missing, issues, False
        rows = store.rows(self.MODULE)
        key = self.NATURAL_KEY
        if key:
            duplicate = next(
                (row for row in rows if row.get(key) == values.get(key)), None
            )
            if duplicate is not None:
                if self._same_payload(duplicate, values):
                    # 同号同内容重投：回放原登记，不再签发一份、不消耗下一号。
                    return duplicate, [], [], True
                return None, [], [self.duplicate_message(values.get(key))], False
        entry = self._build_entry(rows, values)
        rows.append(entry)
        return entry, [], [], False

    def validate_values(self, values: dict[str, Any]) -> list[str]:
        """模块自身的格式/业务校验；矿区与租约继续保留各自实现。"""
        return []

    def duplicate_message(self, key_value: Any) -> str:
        label = self.NATURAL_KEY or "编号"
        return f"{label} {key_value} 已存在"

    def registration_message(self, replayed: bool) -> str:
        return f"{self.ENTITY}已登记"

    def _same_payload(self, existing: dict[str, Any], values: dict[str, Any]) -> bool:
        return all(existing.get(field) == values.get(field) for field in self.LIST_FIELDS)

    def _build_entry(self, rows: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        """收拢后的共用字段入库：普通台账与租约只保留各自声明的业务字段。"""
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        return entry

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        hold = self.ACTION_HOLD
        if hold and action == hold['action']:
            field = hold['match_field']
            if not entry.get(field):
                return None, f"缺少{field}，无法核验"
            if any(row.get(field) == entry[field] and row['status'] == hold['source_status']
                   for row in store.rows(hold['source'])):
                return None, hold['message']
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
