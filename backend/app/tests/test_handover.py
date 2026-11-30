"""证据交割回执领域回归测试。

不依赖网络与第三方库，每个用例使用独立临时快照文件，
通过重建 Store 模拟服务重启，验证断点续交割与归档闭环不变量。

运行：cd backend && .venv/bin/python -m unittest app.tests.test_handover -v
"""
from __future__ import annotations

import os
import tempfile
import unittest

from app.services import handover as handover_module
from app.services.handover import (
    EV_INTERRUPTED,
    EV_READABLE,
    EV_RECEIVED,
    HandoverService,
    ST_COMPLETED,
    ST_PENDING_ARCHIVE,
    ST_REJECTED,
)
from app.services.incident import IncidentService
from app.store import Store


class HandoverDomainTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_file = os.path.join(self.tmp.name, "store.json")
        # 用独立快照替换所有服务模块共享的 store 单例，避免污染其他用例。
        import importlib
        import pkgutil
        import app.services as services_pkg
        import app.services.base as base
        fresh_store = Store(self.data_file)
        self._patched = []
        service_modules = [base]
        for info in pkgutil.iter_modules(services_pkg.__path__):
            module = importlib.import_module(f"app.services.{info.name}")
            if hasattr(module, "store"):
                service_modules.append(module)
        for module in service_modules:
            self._patched.append((module, module.store))
            module.store = fresh_store
        self.svc = HandoverService()
        self.incident_svc = IncidentService()

    def tearDown(self) -> None:
        for module, original in self._patched:
            module.store = original
        self.tmp.cleanup()

    # ------------------------------------------------------------ 辅助
    def _evidence_nos(self, receipt: dict) -> list[str]:
        return [item["材料编号"] for item in receipt["evidence"]]

    def _statuses(self, receipt: dict) -> list[str]:
        return [item["材料状态"] for item in receipt["evidence"]]

    # ------------------------------------------------------------ 用例
    def test_open_receipt_requires_reviewed_incident(self) -> None:
        # E02 还在处置中，不能领回执
        receipt, _ = self.svc.open_receipt("E02")
        self.assertIsNone(receipt)
        self.assertIsNone(self.svc.find_by_code("E02"))

    def test_repeated_review_submission_keeps_single_handover(self) -> None:
        first, _ = self.svc.open_receipt("E92")
        second, msg2 = self.svc.open_receipt("E92")
        import app.services.base as base
        self.assertIsNotNone(first)
        self.assertEqual(first["id"], second["id"])
        self.assertIn("沿用原回执", msg2)
        handover_rows = base.store.rows("handover")
        self.assertEqual(len(handover_rows), 1)
        self.assertEqual(handover_rows[0]["回执编号"], "EHR-E92-01")

    def test_interrupted_upload_is_not_received_and_supplement_is_independent(self) -> None:
        self.svc.open_receipt("E92")
        self.svc.submit_evidence("E92", "照片1", source="记录仪")
        self.svc.submit_evidence("E92", "照片2", interrupted=True, source="手机")
        self.svc.submit_evidence("E92", "照片3", source="补交截屏")
        receipt = self.svc.find_by_code("E92")
        self.assertEqual(self._evidence_nos(receipt),
                         ["E92-EV-01", "E92-EV-02", "E92-EV-03"])
        self.assertEqual(self._statuses(receipt),
                         [EV_RECEIVED, EV_INTERRUPTED, EV_RECEIVED])
        detail = self.svc.get_detail(receipt)
        self.assertEqual(detail["已收材料数"], 2)
        self.assertEqual(detail["待补交数"], 1)
        self.assertEqual(detail["待补交清单"][0]["材料编号"], "E92-EV-02")
        # 每张材料出处独立保留
        sources = {item["材料编号"]: item["出处"] for item in receipt["evidence"]}
        self.assertEqual(len(set(sources.values())), 3)

    def test_archive_catalog_excludes_interrupted_and_blocks_generic_action(self) -> None:
        from app.services.archive import ArchiveService
        self.svc.open_receipt("E92")
        self.svc.submit_evidence("E92", "照片1")
        self.svc.submit_evidence("E92", "照片2", interrupted=True)
        self.svc.submit_evidence("E92", "照片3")
        receipt, _ = self.svc.submit_to_archive("E92")
        archive = self.svc._linked_archive(receipt)
        catalog = {item["材料编号"] for item in archive["调阅清单"]}
        self.assertEqual(catalog, {"E92-EV-01", "E92-EV-03"})
        # 通用归档动作不得绕过回执
        result, message = ArchiveService().run_action(archive["id"], "审核归档")
        self.assertIsNone(result)
        self.assertIn("回执", message)

    def test_inflight_review_conflict_then_approve_completes_incident(self) -> None:
        self.svc.open_receipt("E92")
        self.svc.submit_evidence("E92", "照片1")
        self.svc.submit_evidence("E92", "照片2", interrupted=True)
        self.svc.submit_evidence("E92", "照片3")
        receipt, _ = self.svc.submit_to_archive("E92")
        archive_id = receipt["archive_id"]
        # 在途审核期间补证
        self.svc.submit_evidence("E92", "照片4", round_name="第2轮补交")
        detail_before = self.svc.get_detail(self.svc.find_by_code("E92"))
        self.assertTrue(detail_before["冲突提示"])
        # 重新送审不新增交割
        receipt2, msg = self.svc.submit_to_archive("E92")
        self.assertEqual(receipt2["archive_id"], archive_id)
        self.assertIn("不重复建交割", msg)
        # 审核通过
        approved, _ = self.svc.review_archive("E92", approve=True)
        approved_detail = self.svc.get_detail(approved)
        self.assertEqual(approved_detail["交割状态"], ST_COMPLETED)
        self.assertEqual(approved_detail["可调阅数"], 3)
        self.assertEqual(
            [item["材料编号"] for item in approved_detail["调阅清单"]],
            ["E92-EV-01", "E92-EV-03", "E92-EV-04"],
        )
        incident = self.incident_svc.find_by_code("E92")
        self.assertEqual(incident["证据交割状态"], "证据交割办结")

    def test_reject_then_supplement_then_approve(self) -> None:
        self.svc.open_receipt("E01")
        self.svc.submit_evidence("E01", "更换记录")
        self.svc.submit_to_archive("E01")
        rejected, _ = self.svc.review_archive("E01", approve=False)
        self.assertEqual(rejected["交割状态"], ST_REJECTED)
        self.assertEqual(
            self.incident_svc.find_by_code("E01")["证据交割状态"], "退回补证中")
        self.svc.submit_evidence("E01", "校准凭证", round_name="补证轮次")
        self.svc.submit_to_archive("E01")
        approved, _ = self.svc.review_archive("E01", approve=True)
        self.assertEqual(approved["交割状态"], ST_COMPLETED)

    def test_restart_recovers_receipt_progress_by_original_code(self) -> None:
        self.svc.open_receipt("E92")
        self.svc.submit_evidence("E92", "照片1")
        self.svc.submit_evidence("E92", "照片2", interrupted=True)
        self.svc.submit_evidence("E92", "照片3")
        self.svc.submit_to_archive("E92")
        # 重建 Store 模拟服务重启：从同一快照文件恢复，并同步替换所有服务模块的单例
        import importlib
        import pkgutil
        import app.services as services_pkg
        recovered_store = Store(self.data_file)
        for info in pkgutil.iter_modules(services_pkg.__path__):
            module = importlib.import_module(f"app.services.{info.name}")
            if hasattr(module, "store"):
                module.store = recovered_store
        svc2 = HandoverService()
        receipt = svc2.find_by_code("E92")
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt["回执编号"], "EHR-E92-01")
        self.assertEqual(receipt["交割状态"], ST_PENDING_ARCHIVE)
        detail = svc2.get_detail(receipt)
        self.assertEqual([i["材料编号"] for i in detail["实际收到材料"]],
                         ["E92-EV-01", "E92-EV-03"])
        self.assertEqual([i["材料编号"] for i in detail["待补交清单"]], ["E92-EV-02"])
        # 重启后凭原号继续审核
        approved, _ = svc2.review_archive("E92", approve=True)
        approved_detail = svc2.get_detail(approved)
        self.assertEqual(approved_detail["交割状态"], ST_COMPLETED)
        self.assertTrue(all(i["材料状态"] == EV_READABLE for i in approved_detail["evidence"]
                            if i["材料编号"] != "E92-EV-02"))


if __name__ == "__main__":
    unittest.main()
