"""特情记录领域服务：特情分级、复盘联动、证据交割回执关联与值班日志关联。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class IncidentService(BaseModuleService):
    MODULE = "incident"
    ENTITY = "特情"
    OPERATION_TERM = "复核复盘"
    LIST_FIELDS = ["特情编号", "特情类型", "发生时间", "影响程度", "处置措施", "记录人员",
                   "复盘结论", "处置状态", "证据交割状态", "回执编号", "备注说明"]
    REQUIRED_FIELDS = ["特情类型", "发生时间", "影响程度"]
    STATUS_ORDER = ["草稿", "处置中", "已处置", "已复盘"]
    ACTION_RULES = {"复核复盘": "已复盘", "补充措施": "处置中", "关闭特情": "已复盘"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None:
            entry["特情编号"] = values.get("特情编号") or f"E{entry['id']:02d}"
            entry["证据交割状态"] = "未交割"
            entry["回执编号"] = "—"
            store.save()
        return entry, missing

    def find_by_code(self, incident_code: str) -> dict[str, Any] | None:
        """按特情编号（原请求号）定位特情，重启后仍可凭原号继续。"""
        code = incident_code.strip()
        for row in store.rows(self.MODULE):
            if str(row.get("特情编号", "")).strip() == code:
                return row
        return None

    def mark_handover_progress(
        self,
        incident_id: int,
        handover_no: str,
        status: str,
    ) -> dict[str, Any] | None:
        """接收证据交割回执的进度/审核结果，回写特情记录。

        只有档案员按回执审核通过后才允许写入「证据交割办结」，
        特情记录据此向调阅方展示证据是否已办结。
        """
        incident = store.find(self.MODULE, incident_id)
        if incident is None:
            return None
        incident["证据交割状态"] = status
        incident["回执编号"] = handover_no
        store.save()
        return incident

    def classify_impact_level(self, impact_desc: str) -> str:
        """对影响程度做智能分类：一级(严重)、二级(重大)、三级(一般)。"""
        keywords_severe = ["取消", "坠毁", "重大事故", "人员伤亡", "大面积"]
        keywords_major = ["延误", "返航", "备降", "故障", "中断"]
        desc_lower = impact_desc.lower()
        for kw in keywords_severe:
            if kw in desc_lower:
                return "一级"
        for kw in keywords_major:
            if kw in desc_lower:
                return "二级"
        return "三级"

    def auto_disposition(self, incident_type: str, impact: str) -> dict[str, str]:
        """根据特情类型和影响级别自动推荐处置措施。"""
        rules = {
            ("气象", "一级"): ("立即启动应急响应", "通知所有航线停飞"),
            ("气象", "二级"): ("发布预警通知", "调整航班计划"),
            ("设备", "一级"): ("停机检修", "切换备用设备"),
            ("设备", "二级"): ("派维修人员到场", "限时修复"),
            ("通信", "一级"): ("切换备用通信链路", "通报上级单位"),
            ("通信", "二级"): ("重启通信设备", "记录故障日志"),
        }
        for prefix in ["气象", "设备", "通信"]:
            if prefix in incident_type:
                impact_level = self.classify_impact_level(impact)
                key = (prefix, impact_level)
                if key in rules:
                    primary, secondary = rules[key]
                    return {"primary": primary, "secondary": secondary}
        return {"primary": "人工评估处置", "secondary": "记录并跟踪"}

    def link_to_shift_log(self, incident_id: int, shift_date: str) -> dict[str, Any] | None:
        """将特情关联到对应日期的值班日志。"""
        incident = self.get_entry(incident_id)
        if incident is None:
            return None
        shift_logs = [
            r for r in store.rows("shift_log")
            if r.get("值班日期") == shift_date
        ]
        if not shift_logs:
            return {"incident_id": incident_id, "linked": False, "reason": f"日期{shift_date}无值班日志"}
        log = shift_logs[0]
        existing = log.get("运行异常", "")
        new_anomaly = f"特情#{incident_id}:{incident.get('特情类型','')} [{incident.get('处置状态','')}]"
        log["运行异常"] = f"{existing}; {new_anomaly}" if existing else new_anomaly
        log["pending"] = True
        store.save()
        return {"incident_id": incident_id, "linked": True, "shift_log_id": log["id"]}

    def get_resolved_incidents_for_archive(self) -> list[dict[str, Any]]:
        """获取已复盘特情供归档使用。"""
        return [
            r for r in store.rows(self.MODULE)
            if r.get("status") == "已复盘"
        ]
