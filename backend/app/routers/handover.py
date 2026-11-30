"""证据交割回执接口：特情员提交复盘领回执、断点续传材料、档案员按回执审核。

路由前缀 /api/handover 与通用资源路由 /api/{module} 并存；
证据交割的状态流转只允许发生在本模块的领域服务里。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.handover import HandoverService

router = APIRouter(prefix="/api/handover", tags=["证据交割回执"])
service = HandoverService()


class OpenReceiptPayload(BaseModel):
    incident_code: str = Field(description="特情编号（原请求号），如 E92")
    review_request_no: str | None = Field(default=None, description="复盘请求号，缺省按特情编号生成")


class EvidencePayload(BaseModel):
    incident_code: str
    material_name: str
    material_type: str = "照片"
    source: str = ""
    round_name: str = ""
    # 模拟上传响应中断：为 True 时材料不签收，仅保留带原编号的中断槽位。
    interrupted: bool = False


class ArchiveReviewPayload(BaseModel):
    incident_code: str
    approve: bool
    review_note: str = ""


def _result(receipt: dict[str, Any] | None, message: str) -> dict[str, Any]:
    ok = receipt is not None
    return {
        "ok": ok,
        "message": message,
        "receipt": service.get_detail(receipt) if receipt is not None else None,
    }


@router.post("/receipts")
def open_receipt(payload: OpenReceiptPayload) -> dict[str, Any]:
    """提交复盘时领取回执；同一复盘重复提交幂等返回原回执。"""
    receipt, message = service.open_receipt(payload.incident_code, payload.review_request_no)
    return _result(receipt, message)


@router.get("/receipts/by-code/{incident_code}")
def get_receipt_by_code(incident_code: str) -> dict[str, Any]:
    """凭特情编号（原请求号）找回回执，重启后续审、补交、调阅都从这里继续。"""
    receipt = service.find_by_code(incident_code)
    if receipt is None:
        return {"ok": False, "message": f"特情 {incident_code} 尚无证据交割回执", "receipt": None}
    return {"ok": True, "message": "已找回原回执，可继续交割", "receipt": service.get_detail(receipt)}


@router.get("/receipts/{receipt_no}")
def get_receipt(receipt_no: str) -> dict[str, Any]:
    receipt = service.find_by_receipt_no(receipt_no)
    if receipt is None:
        return {"ok": False, "message": f"回执 {receipt_no} 不存在", "receipt": None}
    return {"ok": True, "message": "ok", "receipt": service.get_detail(receipt)}


@router.post("/evidence")
def submit_evidence(payload: EvidencePayload) -> dict[str, Any]:
    """上传一张证据材料；interrupted=true 模拟上传响应中断（不签收、留中断槽位）。"""
    receipt, message = service.submit_evidence(
        payload.incident_code,
        payload.material_name,
        interrupted=payload.interrupted,
        source=payload.source,
        material_type=payload.material_type,
        round_name=payload.round_name,
    )
    return _result(receipt, message)


@router.post("/archive/submit")
def submit_to_archive(payload: OpenReceiptPayload) -> dict[str, Any]:
    """把回执送档案员签收；重复送审只保留同一条归档记录。"""
    receipt, message = service.submit_to_archive(payload.incident_code)
    return _result(receipt, message)


@router.post("/archive/review")
def review_archive(payload: ArchiveReviewPayload) -> dict[str, Any]:
    """档案员按回执审核：通过才开放调阅并回写特情交割办结；退回则进入补证。"""
    receipt, message = service.review_archive(
        payload.incident_code, payload.approve, review_note=payload.review_note)
    return _result(receipt, message)


@router.get("/access/{incident_code}")
def access_catalog(incident_code: str) -> dict[str, Any]:
    """归档调阅清单：只含实际收到且审核通过开放调阅的材料。"""
    return {"ok": True, **service.access_list(incident_code)}
