"""收拢登记共同入库边界的契约测试。

覆盖：两个登记入口各自的 HTTP/字段/失败约定、同号重投与并发唯一、
材料签收与撤回级联、方案确认回执幂等、旧部署来源补回与挂起取证。
"""

import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

# 必须在导入 app 之前指向临时库，保证 store 单例使用隔离数据库。
_TEMP = tempfile.mkdtemp()
os.environ.setdefault("WORKBENCH_DB", str(Path(_TEMP) / "workbench.sqlite3"))
os.environ.setdefault("DISPATCH_DB", str(Path(_TEMP) / "dispatch.sqlite3"))

from fastapi import HTTPException

from app.intake_fields import PAYLOADS
from app.registration import intake_response, register, resource_response
from app.services import service_for
from app.store import store


ZONE_VALUE = {
    "矿区编号": "ZONE-BJ-101",
    "矿区名称": "京西试验矿",
    "矿种": "铁矿",
    "矿区面积": "5平方公里",
    "许可证号": "C1234567890123",
    "负责人": "钱工",
}


class RegistrationBoundaryTests(unittest.TestCase):
    def setUp(self):
        # 每个用例使用独立数据库，避免种子数据之外的相互影响。
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(
            store, "path", Path(self.temp) / "workbench.sqlite3"
        ))
        # 重建空模块表结构并写入种子。
        import sqlite3
        from app.seed import SEED_ROWS
        import json
        conn = sqlite3.connect(store.path)
        conn.execute("CREATE TABLE modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
        conn.executemany(
            "INSERT INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in SEED_ROWS.items()],
        )
        conn.commit()
        conn.close()

    def test_two_entries_keep_own_http_contracts_for_missing(self):
        # 类型化入口：422 + detail.missing 结构
        with self.assertRaises(HTTPException) as error:
            intake_response("zone", {"矿区名称": "x", "矿种": "煤"})
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(error.exception.detail, {"missing": ["矿区编号"]})

        # 通用入口：200（不抛异常）+ ok=false 的消息结构
        result = resource_response("zone", {"矿区名称": "x", "矿种": "煤"})
        self.assertFalse(result.ok)
        self.assertEqual(result.message, "缺少必填字段：矿区编号")
        self.assertIsNone(result.entry)

    def test_two_entries_keep_own_shape_for_business_errors(self):
        with self.assertRaises(HTTPException) as error:
            intake_response("zone", {**ZONE_VALUE, "矿区编号": "BAD"})
        self.assertEqual(error.exception.status_code, 422)
        self.assertIn("矿区编号需为ZONE-地区-数字格式", error.exception.detail["missing"][0])

        result = resource_response("zone", {**ZONE_VALUE, "矿区编号": "BAD"})
        self.assertFalse(result.ok)
        self.assertIn("矿区编号需为ZONE-地区-数字格式", result.message)

    def test_typed_intake_models_still_reject_unknown_and_missing(self):
        for key, model in PAYLOADS.items():
            with self.subTest(key=key):
                schema = model.model_json_schema()
                values = {field: "记录" for field in schema["required"]}
                from pydantic import ValidationError
                with self.assertRaises(ValidationError):
                    model(**(values | {"未知字段": "无效"}))
                with self.assertRaises(ValidationError):
                    model()

    def test_same_number_replay_returns_original_receipt(self):
        first = register("zone", dict(ZONE_VALUE))
        self.assertTrue(first.ok)
        again = register("zone", dict(ZONE_VALUE))
        self.assertTrue(again.replayed)
        self.assertEqual(again.entry["id"], first.entry["id"])
        rows = [r for r in store.rows("zone") if r["矿区编号"] == ZONE_VALUE["矿区编号"]]
        self.assertEqual(len(rows), 1)

    def test_same_number_conflict_does_not_consume_next_serial(self):
        first = register("zone", dict(ZONE_VALUE))
        conflict = register("zone", {**ZONE_VALUE, "负责人": "换人"})
        self.assertFalse(conflict.ok)
        self.assertEqual(conflict.issues, [f"矿区编号 {ZONE_VALUE['矿区编号']} 已存在"])
        second = register("zone", {**ZONE_VALUE, "矿区编号": "ZONE-BJ-102",
                                   "矿区名称": "京西二号矿"})
        self.assertEqual(second.entry["id"], first.entry["id"] + 1)

    def test_concurrent_same_zone_produces_single_registration(self):
        barrier = threading.Barrier(2)
        outcomes = []

        def worker():
            barrier.wait()
            outcomes.append(register("zone", dict(ZONE_VALUE)))

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        ids = {r.entry["id"] for r in outcomes if r.ok}
        self.assertEqual(len(ids), 1)
        rows = [r for r in store.rows("zone") if r["矿区编号"] == ZONE_VALUE["矿区编号"]]
        self.assertEqual(len(rows), 1)

    def test_ledger_and_lease_keep_only_declared_fields(self):
        reserve = register("reserve", {
            "矿区编号": "ZONE-BJ-101", "矿种": "铁矿", "探明储量": "1亿吨",
            "非法字段": "x",
        })
        self.assertNotIn("非法字段", reserve.entry)
        lease = register("lease", {
            "任务编号": "DISP-SAFE-000101", "租约时长": "8小时",
            "领取时间": "2026-11-15 09:00", "非法字段": "x",
        })
        self.assertTrue(lease.ok)
        self.assertNotIn("非法字段", lease.entry)
        # 租约无唯一键：同任务可重复登记，各自校验仍然生效
        again = register("lease", {
            "任务编号": "DISP-SAFE-000101", "租约时长": "8小时",
            "领取时间": "2026-11-15 09:00",
        })
        self.assertNotEqual(again.entry["id"], lease.entry["id"])
        bad = register("lease", {"任务编号": "BAD", "租约时长": "8小时",
                                 "领取时间": "2026-11-15 09:00"})
        self.assertFalse(bad.ok)
        self.assertIn("任务编号格式应为DISP-类型-6位数字", bad.issues)


class SignoffAndPlanFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "path", Path(self.temp) / "workbench.sqlite3"))
        import sqlite3
        from app.seed import SEED_ROWS
        import json
        conn = sqlite3.connect(store.path)
        conn.execute("CREATE TABLE modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
        conn.executemany(
            "INSERT INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in SEED_ROWS.items()],
        )
        conn.commit()
        conn.close()
        self.zone_service = service_for("zone")
        self.plan_service = service_for("plan")
        self.signoff_service = service_for("signoff")
        self.zone = register("zone", dict(ZONE_VALUE))
        self.plan = register("plan", {
            "矿区编号": ZONE_VALUE["矿区编号"],
            "方案编号": "PLAN-BJ-9001",
            "开采方式": "地下开采",
        })

    def _signoff(self, plan_no="PLAN-BJ-9001", handler="李经办"):
        return register("signoff", {
            "方案编号": plan_no,
            "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": str(self.zone.entry["id"]),
            "经办人": handler,
            "签收时间": "2026-11-15 08:00",
        })

    def test_signoff_requires_matching_registered_receipt(self):
        result = register("signoff", {
            "方案编号": "PLAN-OTHER", "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": "999", "经办人": "李经办", "签收时间": "t",
        })
        self.assertFalse(result.ok)
        self.assertIn("回执不一致", result.issues[0])

    def test_plan_confirmation_needs_valid_signoff_and_registered_zone(self):
        entry, message = self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.assertIsNone(entry)
        self.assertIn("缺少有效材料签收", message)

        self._signoff()
        entry, message = self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.assertEqual(entry["status"], "待确认")
        self.assertIn("RCPT-PLAN", message)

    def test_confirmation_receipt_is_independent_and_idempotent(self):
        self._signoff()
        self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        entry, message = self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.assertIn("重复请求不再签发", message)
        self.assertEqual(len(store.rows("plan_receipt")), 1)

    def test_zone_withdrawal_cascades_signoff_and_blocks_reuse(self):
        self._signoff()
        self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.zone_service.run_action(self.zone.entry["id"], "撤回记录")
        self.assertIsNone(self.signoff_service.active_signoff("PLAN-BJ-9001"))

        # 在途方案：撤回后再确认需补证，且不会重签回执
        entry, message = self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.assertIsNone(entry)
        self.assertIn("补证", message)
        self.assertEqual(len(store.rows("plan_receipt")), 1)

        # 新申请不能借原签收通过
        new_plan = register("plan", {
            "矿区编号": ZONE_VALUE["矿区编号"], "方案编号": "PLAN-BJ-9009",
            "开采方式": "露天",
        })
        entry, message = self.plan_service.run_action(new_plan.entry["id"], "提交确认")
        self.assertIsNone(entry)
        self.assertIn("缺少有效材料签收", message)

        # 矿区恢复登记并重新签收后，新申请可办理，在途方案也可再次办理
        self.zone_service.run_action(self.zone.entry["id"], "提交矿区")
        register("signoff", {
            "方案编号": "PLAN-BJ-9009", "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": str(self.zone.entry["id"]), "经办人": "王经办",
            "签收时间": "2026-11-16 08:00",
        })
        entry, _ = self.plan_service.run_action(new_plan.entry["id"], "提交确认")
        self.assertEqual(entry["status"], "待确认")

        register("signoff", {
            "方案编号": "PLAN-BJ-9001", "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": str(self.zone.entry["id"]), "经办人": "李经办",
            "签收时间": "2026-11-17 08:00",
        })
        entry, _ = self.plan_service.run_action(self.plan.entry["id"], "提交确认")
        self.assertEqual(entry["status"], "待确认")
        # 在途方案复用原回执，仍只有一份回执；新方案新增一份
        self.assertEqual(len(store.rows("plan_receipt")), 2)

    def test_duplicate_signoff_does_not_sign_twice(self):
        first = self._signoff()
        again = self._signoff()
        self.assertTrue(again.replayed)
        self.assertEqual(again.entry["id"], first.entry["id"])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "path", Path(self.temp) / "workbench.sqlite3"))
        import sqlite3
        from app.seed import SEED_ROWS
        import json
        conn = sqlite3.connect(store.path)
        conn.execute("CREATE TABLE modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
        conn.executemany(
            "INSERT INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in SEED_ROWS.items()],
        )
        conn.commit()
        conn.close()
        self.recovery = service_for("recovery")
        self.zone = register("zone", dict(ZONE_VALUE))

    def test_verifiable_input_recovers_source(self):
        result = register("recovery", {
            "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": str(self.zone.entry["id"]),
            "原始输入摘要": "京西试验矿 许可证C1234567890123 纸质卷宗",
            "经办人": "档案员",
        })
        self.assertEqual(result.entry["status"], "已补回")
        self.assertIn("来源已补回", result.message)

    def test_insufficient_evidence_is_held_not_created_as_new(self):
        result = register("recovery", {
            "矿区编号": ZONE_VALUE["矿区编号"],
            "登记号": str(self.zone.entry["id"]),
            "原始输入摘要": "一张便签",
            "经办人": "档案员",
        })
        self.assertEqual(result.entry["status"], "待取证")
        self.assertTrue(result.entry["abnormal"])
        self.assertIn("挂起取证", result.message)
        zone_count = len(store.rows("zone"))

        # 补入充分证据后可转为已补回，且不新建矿区
        updated, message = self.recovery.supplement_evidence(
            result.entry["id"],
            {"原始输入摘要": "京西试验矿 许可证C1234567890123 卷宗"},
        )
        self.assertEqual(updated["status"], "已补回")
        self.assertIn("来源已补回", message)
        self.assertEqual(len(store.rows("zone")), zone_count)

    def test_unknown_zone_cannot_be_created_through_recovery(self):
        result = register("recovery", {
            "矿区编号": "ZONE-XX-999", "登记号": "1",
            "原始输入摘要": "京西试验矿", "经办人": "档案员",
        })
        self.assertFalse(result.ok)
        self.assertIn("不得认定为新建", result.issues[0])


if __name__ == "__main__":
    unittest.main()
