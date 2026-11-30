"""证据交割回执领域服务。

一次特情复盘对应一张证据交割回执（按特情编号幂等创建），特情员提交复盘后
即使服务重启，仍可凭原特情编号找回原回执继续交割。

关键不变量：
1. 连续重复提交同一份复盘只保留一张回执、一次归档交割，不重复建单；
2. 每张材料按回执内顺序独立编号并保留独立出处，补证不覆盖、不吞并原材料；
3. 传输中断只留下「传输中断、未签收」槽位，不计入实际收到的材料；
4. 归档调阅清单始终等于「实际收到且审核通过开放调阅」的材料，
   未收到的照片永远不会显示成可调阅；
5. 情报归档必须按回执审核，审核结果回写特情后，特情才显示证据交割办结。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.incident import IncidentService
from app.store import store

# 证据材料的处理状态
EV_RECEIVED = "已接收"          # 已实际收到，可核对原编号
EV_INTERRUPTED = "传输中断"     # 上传响应中断，未签收，须按原编号补交
EV_READABLE = "可调阅"          # 归档审核通过后开放调阅

# 回执交割状态
ST_DRAFT = "待交割"
ST_IN_PROGRESS = "交割中"
ST_PENDING_ARCHIVE = "归档待审"
ST_REJECTED = "归档驳回"
ST_COMPLETED = "交割办结"

# 特情记录上展示的证据交割状态
INCIDENT_ORDERED = "已提交交割"
INCIDENT_IN_PROGRESS = "证据交割中"
INCIDENT_PENDING_ARCHIVE = "待归档审核"
INCIDENT_REJECTED = "退回补证中"
INCIDENT_COMPLETED = "证据交割办结"


class HandoverService(BaseModuleService):
    MODULE = "handover"
    ENTITY = "证据交割回执"
    LIST_FIELDS = ["回执编号", "特情编号", "复盘请求号", "交割状态", "已收材料数",
                   "待补交数", "可调阅数", "归档编号", "创建时间", "更新时间", "备注说明"]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = [ST_DRAFT, ST_IN_PROGRESS, ST_PENDING_ARCHIVE, ST_REJECTED, ST_COMPLETED]
    # 证据交割的业务动作全部走专用接口，通用动作入口不开放，避免绕过回执规则。
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------ 查询
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 回执只能由「提交复盘」流程按特情编号幂等创建，禁止通用登记绕过。
        return None, ["证据交割回执须通过 /api/handover/receipts 提交复盘后领取"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        return None, "证据交割状态须按回执流程（上传材料/送审/审核）流转，无通用动作"

    def find_by_receipt_no(self, receipt_no: str) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if row.get("回执编号") == receipt_no.strip():
                return row
        return None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        """通用列表同样返回派生统计（已收/待补交/可调阅），与详情口径一致。"""
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [self.get_detail(item) for item in items], total

    def find_by_incident(self, incident_id: int) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if int(row.get("incident_id", 0)) == incident_id:
                return row
        return None

    def find_by_code(self, incident_code: str) -> dict[str, Any] | None:
        incident = IncidentService().find_by_code(incident_code)
        if incident is None:
            return None
        return self.find_by_incident(int(incident["id"]))

    def get_detail(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """组装回执详情：实际可读材料、待补交内容、调阅清单均由事实材料派生。"""
        evidence = list(receipt.get("evidence", []))
        # 实际收到 = 已接收 + 已开放调阅；传输中断槽位不算收到。
        received = [item for item in evidence if item["材料状态"] in (EV_RECEIVED, EV_READABLE)]
        interrupted = [item for item in evidence if item["材料状态"] == EV_INTERRUPTED]
        pending_review = [item for item in evidence if item["材料状态"] == EV_RECEIVED]
        readable = [item for item in evidence if item["材料状态"] == EV_READABLE]
        # 调阅清单只能包含实际收到且开放调阅的材料；中断槽位永不出现。
        access_list = [
            {
                "材料编号": item["材料编号"],
                "材料名称": item["材料名称"],
                "出处": item["出处"],
                "来源轮次": item["来源轮次"],
                "归档编号": receipt.get("归档编号", "—"),
            }
            for item in readable
        ]
        # 待审清单 = 已签收但档案员尚未审核开放的材料，供档案员按回执核对。
        review_list = [
            {
                "材料编号": item["材料编号"],
                "材料名称": item["材料名称"],
                "出处": item["出处"],
                "来源轮次": item["来源轮次"],
            }
            for item in pending_review
        ]
        pending_supplements = [
            {
                "材料编号": item["材料编号"],
                "材料名称": item["材料名称"],
                "中断时间": item.get("更新时间", ""),
                "说明": "上传响应中断未签收，须按原编号补交",
            }
            for item in interrupted
        ]
        archive = None
        if receipt.get("archive_id"):
            archive = store.find("archive", int(receipt["archive_id"]))
        return {
            **receipt,
            "已收材料数": len(received),
            "中断槽位数": len(interrupted),
            "待补交数": len(interrupted),
            "可调阅数": len(readable),
            "实际收到材料": received,
            "中断材料": interrupted,
            "待审清单": review_list,
            "待补交清单": pending_supplements,
            "调阅清单": access_list,
            "归档记录": archive,
            "冲突提示": self._conflict_notes(receipt, archive),
        }

    @staticmethod
    def _conflict_notes(receipt: dict[str, Any], archive: dict[str, Any] | None) -> list[str]:
        """两轮资料与在途归档确认发生冲突时给出可核对的提示。"""
        notes: list[str] = []
        if not archive:
            return notes
        received_nos = {
            item["材料编号"]
            for item in receipt.get("evidence", [])
            if item["材料状态"] in (EV_RECEIVED, EV_READABLE)
        }
        archived_nos = {item.get("材料编号") for item in archive.get("调阅清单", [])}
        missing = sorted(received_nos - archived_nos)
        if missing and archive.get("status") == "待审核":
            notes.append(
                "旧归档审核仍在途，补交材料尚未纳入在途清单："
                + "、".join(missing)
                + "；档案员将按最新回执重新核对，未签收材料不开放调阅"
            )
        ghost = sorted(archived_nos - received_nos)
        if ghost:
            notes.append("调阅清单含回执未实际签收的材料：" + "、".join(ghost))
        return notes

    # ------------------------------------------------------------------ 建回执
    def open_receipt(self, incident_code: str, review_request_no: str | None = None) -> tuple[dict[str, Any] | None, str]:
        """提交复盘时幂等领取回执：同一特情复盘重复提交只返回原回执。"""
        incident = IncidentService().find_by_code(incident_code)
        if incident is None:
            return None, f"特情编号 {incident_code} 不存在，无法创建证据交割回执"
        if incident.get("status") != "已复盘":
            return None, f"特情 {incident_code} 尚未完成复盘，不能交割复盘证据"
        existing = self.find_by_incident(int(incident["id"]))
        if existing is not None:
            # 连续提交两次原复盘：只保留一次交割，直接返回原回执。
            return existing, "该复盘已存在证据交割回执，沿用原回执继续交割"
        now = self._now()
        seq = sum(1 for row in store.rows(self.MODULE) if row.get("特情编号") == incident_code) + 1
        receipt_no = f"EHR-{incident_code}-{seq:02d}"
        receipt = {
            "id": store.next_id(self.MODULE),
            "回执编号": receipt_no,
            "特情编号": incident_code,
            "incident_id": incident["id"],
            "复盘请求号": review_request_no or f"REV-{incident_code}",
            "交割状态": ST_DRAFT,
            "evidence": [],
            "archive_id": None,
            "归档编号": "—",
            "创建时间": now,
            "更新时间": now,
            "备注说明": "提交复盘后生成，凭特情编号可断点续交割",
            "status": ST_DRAFT,
            "pending": True,
            "abnormal": False,
        }
        store.rows(self.MODULE).append(receipt)
        IncidentService().mark_handover_progress(int(incident["id"]), receipt_no, INCIDENT_ORDERED)
        store.save()
        return receipt, "证据交割回执已生成"

    # ------------------------------------------------------------------ 上传材料
    def submit_evidence(
        self,
        incident_code: str,
        material_name: str,
        *,
        interrupted: bool = False,
        source: str = "",
        material_type: str = "照片",
        round_name: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """特情员上传一张证据材料；interrupted=True 模拟上传响应中断。

        中断时材料不签收，仅保留带原编号的中断槽位；之后补交走同一接口，
        新照片获得独立编号与独立出处，不覆盖中断槽位。
        """
        receipt = self.find_by_code(incident_code)
        if receipt is None:
            return None, f"特情 {incident_code} 还没有证据交割回执，请先提交复盘"
        now = self._now()
        seq = len(receipt["evidence"]) + 1
        material_no = f"{incident_code}-EV-{seq:02d}"
        # 已办结后补证：新轮次保留独立出处，回执回到交割中并要求档案员重新审核。
        round_no = round_name or (
            f"第{self._round_count(receipt) + 1}轮补交"
            if receipt["交割状态"] == ST_COMPLETED
            else "首轮交割"
        )
        item = {
            "材料编号": material_no,
            "材料名称": material_name,
            "材料类型": material_type,
            "出处": source or f"特情{incident_code}现场采集",
            "来源轮次": round_no,
            "材料状态": EV_INTERRUPTED if interrupted else EV_RECEIVED,
            "上传时间": now,
            "更新时间": now,
            "签收说明": "上传响应中断，未签收，须按原编号补交" if interrupted else "已签收并持久保存",
        }
        receipt["evidence"].append(item)
        receipt["更新时间"] = now
        if interrupted:
            receipt["交割状态"] = ST_IN_PROGRESS
            incident_status = INCIDENT_IN_PROGRESS
            message = f"{material_no} 上传响应中断未签收，已留中断槽位，须按原编号补交"
        else:
            receipt["交割状态"] = ST_IN_PROGRESS
            incident_status = INCIDENT_IN_PROGRESS
            message = f"{material_no} 已接收并签收，材料编号已持久化"
        # 在途归档遇到新一轮补交：标记冲突，待档案员按最新回执重审。
        archive = self._linked_archive(receipt)
        if archive is not None and archive.get("status") == "待审核":
            receipt["备注说明"] = "补交材料与在途归档审核冲突，需按最新回执重新核对"
        receipt["status"] = receipt["交割状态"]
        IncidentService().mark_handover_progress(
            int(receipt["incident_id"]), receipt["回执编号"], incident_status)
        store.save()
        return receipt, message

    @staticmethod
    def _round_count(receipt: dict[str, Any]) -> int:
        rounds = {item.get("来源轮次", "") for item in receipt.get("evidence", [])}
        return len(rounds)

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _linked_archive(self, receipt: dict[str, Any]) -> dict[str, Any] | None:
        if not receipt.get("archive_id"):
            return None
        return store.find("archive", int(receipt["archive_id"]))

    # ------------------------------------------------------------------ 送归档
    def submit_to_archive(self, incident_code: str) -> tuple[dict[str, Any] | None, str]:
        """特情员把回执送档案员签收；重复送审只保留同一条归档记录。"""
        receipt = self.find_by_code(incident_code)
        if receipt is None:
            return None, f"特情 {incident_code} 没有可送审的证据交割回执"
        evidence = receipt.get("evidence", [])
        received = [item for item in evidence if item["材料状态"] in (EV_RECEIVED, EV_READABLE)]
        if not received:
            return None, "回执尚无实际签收的材料，不能送归档审核"
        now = self._now()
        # 调阅清单候选严格等于实际收到的材料；中断槽位不进清单。
        access_candidates = [
            {
                "材料编号": item["材料编号"],
                "材料名称": item["材料名称"],
                "出处": item["出处"],
                "来源轮次": item["来源轮次"],
            }
            for item in received
        ]
        archive_rows = store.rows("archive")
        archive = self._linked_archive(receipt)
        if archive is None:
            archive = {
                "id": store.next_id("archive"),
                "归档编号": f"ARCH-EV-{incident_code}",
                "情报类型": "特情复盘证据",
                "原始数据": f"特情{incident_code}证据交割回执{receipt['回执编号']}",
                "归档日期": now[:10],
                "保存期限": "5年",
                "归档人员": "档案管理员",
                "归档状态": "待审核",
                "备注说明": f"按回执{receipt['回执编号']}签收审核",
                "回执编号": receipt["回执编号"],
                "特情编号": incident_code,
                "调阅清单": access_candidates,
                "status": "待审核",
                "pending": True,
                "abnormal": False,
            }
            archive_rows.append(archive)
            receipt["archive_id"] = archive["id"]
            message = "回执已送归档，档案员按回执签收审核"
        else:
            # 连续两次提交原复盘：同一条归档记录刷新为最新实际收到材料，不新增交割。
            archive["调阅清单"] = access_candidates
            archive["status"] = "待审核"
            archive["归档状态"] = "待审核"
            archive["pending"] = True
            archive["备注说明"] = f"按回执{receipt['回执编号']}重新核对（重复/补交后送审）"
            message = "该回执已有在途归档，已按最新实际收到材料刷新，不重复建交割"
        receipt["归档编号"] = archive["归档编号"]
        receipt["交割状态"] = ST_PENDING_ARCHIVE
        receipt["status"] = ST_PENDING_ARCHIVE
        receipt["更新时间"] = now
        IncidentService().mark_handover_progress(
            int(receipt["incident_id"]), receipt["回执编号"], INCIDENT_PENDING_ARCHIVE)
        store.save()
        return receipt, message

    # ------------------------------------------------------------------ 归档审核
    def review_archive(
        self,
        incident_code: str,
        approve: bool,
        *,
        review_note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """档案员按证据交割回执办理审核并决定是否开放调阅。"""
        receipt = self.find_by_code(incident_code)
        if receipt is None:
            return None, f"特情 {incident_code} 没有证据交割回执"
        archive = self._linked_archive(receipt)
        if archive is None:
            return None, "回执尚未送归档，无在途审核任务"
        now = self._now()
        receipt["更新时间"] = now
        archive["审核时间"] = now
        archive["审核意见"] = review_note or ("审核通过，开放调阅" if approve else "退回补充材料")
        if approve:
            received_nos = {
                item["材料编号"]
                for item in receipt["evidence"]
                if item["材料状态"] in (EV_RECEIVED, EV_READABLE)
            }
            # 以实际收到材料为准重建调阅清单，杜绝未收到照片显示成可调阅。
            final_list = [
                item for item in archive.get("调阅清单", [])
                if item.get("材料编号") in received_nos
            ]
            archive["调阅清单"] = final_list
            for item in receipt["evidence"]:
                if item["材料状态"] in (EV_RECEIVED, EV_READABLE):
                    item["材料状态"] = EV_READABLE
                    item["更新时间"] = now
            archive["status"] = "已归档"
            archive["归档状态"] = "已归档"
            archive["pending"] = False
            receipt["交割状态"] = ST_COMPLETED
            receipt["status"] = ST_COMPLETED
            receipt["pending"] = False
            IncidentService().mark_handover_progress(
                int(receipt["incident_id"]), receipt["回执编号"], INCIDENT_COMPLETED)
            message = f"审核通过，{len(final_list)}份材料开放调阅，特情证据交割办结"
        else:
            archive["status"] = "草稿"
            archive["归档状态"] = "草稿"
            archive["pending"] = True
            receipt["交割状态"] = ST_REJECTED
            receipt["status"] = ST_REJECTED
            IncidentService().mark_handover_progress(
                int(receipt["incident_id"]), receipt["回执编号"], INCIDENT_REJECTED)
            message = "审核退回，特情员按回执待补交清单补证后重新送审"
        store.save()
        return receipt, message

    def access_list(self, incident_code: str) -> dict[str, Any]:
        """调阅方查询：清单与实际收到且开放调阅的材料保持一致。"""
        receipt = self.find_by_code(incident_code)
        if receipt is None:
            return {"特情编号": incident_code, "可调阅材料": [], "说明": "尚无证据交割回执"}
        detail = self.get_detail(receipt)
        return {
            "特情编号": incident_code,
            "回执编号": receipt["回执编号"],
            "归档编号": receipt.get("归档编号", "—"),
            "可调阅材料": detail["调阅清单"],
            "可调阅数": detail["可调阅数"],
            "待补交清单": detail["待补交清单"],
        }
