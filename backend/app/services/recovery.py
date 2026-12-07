"""旧部署矿区来源补回台账。

对早已存在但缺少接收记录的矿区，不从登记入口按新建处理，而是凭可核验的
原始输入（矿区名称、许可证号等）与登记号反查已登记矿区：核对一致则补回
来源；证据不足的单独挂起取证，绝不认定为新建。挂起记录补证后可重新核验。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RecoveryService(BaseModuleService):
    MODULE = "recovery"
    ENTITY = "来源补回"
    LIST_FIELDS = ["矿区编号", "登记号", "原始输入摘要", "补证说明", "经办人"]
    REQUIRED_FIELDS = ["矿区编号", "登记号", "原始输入摘要", "经办人"]
    STATUS_ORDER = ["待取证", "已补回"]
    ACTION_RULES = {"补证确认": "已补回"}
    NEGATIVE_ACTIONS: list[str] = []
    NATURAL_KEY = "矿区编号"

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
        duplicate = next(
            (row for row in rows if row.get("矿区编号") == values.get("矿区编号")), None
        )
        if duplicate is not None:
            if self._same_payload(duplicate, values):
                return duplicate, [], [], True
            return None, [], [f"矿区编号 {values.get('矿区编号')} 已有来源补回记录"], False

        zone = next(
            (row for row in store.rows("zone")
             if row.get("矿区编号") == values.get("矿区编号")),
            None,
        )
        if zone is None:
            # 没有可对应的已登记矿区：不能借补回流程新建矿区。
            return None, [], [
                f"矿区编号 {values.get('矿区编号')} 无已登记记录，补回来源不得认定为新建"
            ], False

        sufficient, reason = self._evidence_sufficient(zone, values)
        entry = self._build_entry(rows, values)
        if sufficient:
            entry["status"] = "已补回"
            entry["pending"] = False
            entry["abnormal"] = False
        else:
            # 证据不足：单独挂起取证，而不是认定为新建。
            entry["status"] = "待取证"
            entry["pending"] = True
            entry["abnormal"] = True
            entry["补证说明"] = reason
        rows.append(entry)
        return entry, [], [], False

    @staticmethod
    def _evidence_sufficient(zone: dict[str, Any], values: dict[str, Any]) -> tuple[bool, str]:
        if str(zone.get("id")) != str(values.get("登记号")):
            return False, "登记号与矿区登记回执不一致，需补充原始登记凭证"
        summary = str(values.get("原始输入摘要") or "")
        if str(zone.get("矿区名称") or "") not in summary:
            return False, "原始输入未包含可核验的矿区名称，挂起取证"
        licence = str(zone.get("许可证号") or "")
        if licence and licence != "待申请" and licence not in summary:
            return False, "原始输入缺少许可证号佐证，挂起取证"
        return True, ""

    def registration_message(self, replayed: bool) -> str:
        # 消息在 register 内按状态区分更准确，这里仅作兜底，实际由入口读取 entry。
        return f"{self.ENTITY}已登记"

    def describe_result(self, entry: dict[str, Any]) -> str:
        if entry.get("status") == "已补回":
            return f"矿区 {entry.get('矿区编号')} 来源已补回"
        return f"矿区 {entry.get('矿区编号')} 证据不足，已单独挂起取证"

    def _run_action(self, entry_id: int, action: str):
        if action != "补证确认":
            return super()._run_action(entry_id, action)
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        return self._reevaluate(entry)

    def supplement_evidence(self, entry_id: int, evidence: dict[str, Any]):
        """挂起取证记录补入新材料后重新核验，整个过程在同一写事务内。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            for field in self.LIST_FIELDS:
                if evidence.get(field) is not None:
                    entry[field] = evidence[field]
            return self._reevaluate(entry)

    def _reevaluate(self, entry: dict[str, Any]):
        zone = next(
            (row for row in store.rows("zone")
             if row.get("矿区编号") == entry.get("矿区编号")),
            None,
        )
        sufficient, reason = self._evidence_sufficient(zone or {}, entry)
        if not sufficient:
            entry["status"] = "待取证"
            entry["pending"] = True
            entry["abnormal"] = True
            entry["补证说明"] = reason
            return None, f"补证仍不充分：{reason}"
        entry["status"] = "已补回"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, f"矿区 {entry.get('矿区编号')} 来源已补回"
