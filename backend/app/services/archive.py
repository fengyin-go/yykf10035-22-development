"""情报归档领域服务：跨模块归档联动、检索与保存期管理。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ArchiveService(BaseModuleService):
    MODULE = "archive"
    ENTITY = "归档记录"
    OPERATION_TERM = "审核归档"
    LIST_FIELDS = ["归档编号", "情报类型", "原始数据", "归档日期", "保存期限", "归档人员",
                   "归档状态", "回执编号", "特情编号", "备注说明"]
    REQUIRED_FIELDS = ["归档编号", "情报类型", "原始数据"]
    STATUS_ORDER = ["草稿", "待审核", "已归档", "已调阅"]
    ACTION_RULES = {"审核归档": "已归档", "退回补充": "草稿", "办理调阅": "已调阅"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """证据交割归档必须按回执经专用审核接口办理，通用动作不得绕过回执。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is not None and entry.get("回执编号") and entry.get("回执编号") != "—":
            return None, "该归档关联证据交割回执，须在证据交割模块按回执办理审核与调阅"
        result = super().run_action(entry_id, action)
        return result

    def get_access_catalog(self, archive_id: int) -> list[dict[str, Any]]:
        """调阅清单只读返回已签收并开放调阅的材料，未收到的材料不会出现。"""
        entry = store.find(self.MODULE, archive_id)
        if entry is None:
            return []
        return [dict(item) for item in entry.get("调阅清单", [])]

    def archive_observation_records(self, station_code: str) -> list[dict[str, Any]]:
        """将已封存的观测记录打包归档。"""
        obs_records = [
            r for r in store.rows("observation")
            if r.get("观测站点") == station_code and r.get("status") == "已封存"
        ]
        archived = []
        base_id = max((int(r.get("id", 0)) for r in store.rows(self.MODULE)), default=0)
        for i, obs in enumerate(obs_records):
            arch_id = f"ARCH-{datetime.now().strftime('%Y%m%d')}-{i+1:04d}"
            entry = {
                "id": base_id + i + 1,
                "归档编号": arch_id,
                "情报类型": "气象观测",
                "原始数据": f"站点{obs.get('观测站点','')}观测ID#{obs['id']}",
                "归档日期": datetime.now().strftime("%Y-%m-%d"),
                "保存期限": "5年",
                "归档人员": "自动归档系统",
                "归档状态": "已归档",
                "备注说明": f"批量归档,来源:observation#{obs['id']}",
                "status": "已归档",
                "pending": False,
                "abnormal": False,
            }
            store.rows(self.MODULE).append(entry)
            archived.append(entry)
        store.save()
        return archived

    def archive_quality_reports(self) -> list[dict[str, Any]]:
        """将已签认的质量评估报告打包归档。"""
        quality_records = [
            r for r in store.rows("quality")
            if r.get("status") == "已签认"
        ]
        archived = []
        base_id = max((int(r.get("id", 0)) for r in store.rows(self.MODULE)), default=0)
        for i, qr in enumerate(quality_records):
            arch_id = f"ARCH-Q-{datetime.now().strftime('%Y%m%d')}-{i+1:04d}"
            entry = {
                "id": base_id + i + 1,
                "归档编号": arch_id,
                "情报类型": "质量评估",
                "原始数据": f"{qr.get('评估对象','')}评分{qr.get('评估得分','')}",
                "归档日期": datetime.now().strftime("%Y-%m-%d"),
                "保存期限": "3年",
                "归档人员": "自动归档系统",
                "归档状态": "已归档",
                "备注说明": f"来源:quality#{qr['id']}",
                "status": "已归档",
                "pending": False,
                "abnormal": False,
            }
            store.rows(self.MODULE).append(entry)
            archived.append(entry)
        store.save()
        return archived

    def get_expiring_archives(self, days_before_expiry: int = 30) -> list[dict[str, Any]]:
        """查找即将到保存期限的归档记录。"""
        import datetime as dt
        from datetime import timedelta
        today = dt.date.today()
        cutoff = today + timedelta(days=days_before_expiry)
        expiring = []
        for r in store.rows(self.MODULE):
            try:
                expiry = dt.date.fromisoformat(r.get("保存期限", "1970-01-01"))
            except (ValueError, TypeError):
                continue
            if r.get("status") == "已归档" and today <= expiry <= cutoff:
                expiring.append(r)
        return expiring

    def get_archived_by_type(self, archive_type: str) -> list[dict[str, Any]]:
        """按情报类型检索已归档记录。"""
        return [
            r for r in store.rows(self.MODULE)
            if r.get("情报类型") == archive_type and r.get("status") == "已归档"
        ]