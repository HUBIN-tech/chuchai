"""
审批申报 API 路由

提供出差申请的提交、列表、审批/驳回/撤销等接口
"""
import json
import logging
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_admin
from services.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    InvalidApprovalStateError,
)
from database.models.approval_record import ApprovalRecord
from schemas.approval import (
    ApprovalCreate,
    ApprovalDecision,
    ApprovalCancel,
    ApprovalResponse,
    ApprovalListResponse,
    AttachBookingRequest,
)
from schemas.booking import BookingListResponse, BookingResponse
from api.v1.bookings import _serialize as _serialize_booking

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


def _serialize(record: ApprovalRecord) -> ApprovalResponse:
    """ORM对象转响应模型,反序列化 related_bookings"""
    related = None
    if record.related_bookings:
        try:
            related = json.loads(record.related_bookings)
        except json.JSONDecodeError:
            logger.warning(f"审批记录 {record.id} related_bookings 解析失败")

    return ApprovalResponse(
        id=record.id,
        user_id=record.user_id,
        applicant_name=record.applicant_name,
        trip_type=record.trip_type,
        destination=record.destination,
        start_date=record.start_date,
        end_date=record.end_date,
        estimated_cost=record.estimated_cost,
        reason=record.reason,
        approver=record.approver,
        approval_status=record.approval_status,
        approval_comment=record.approval_comment,
        approved_at=record.approved_at,
        related_bookings=related,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post(
    "",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
    summary="提交出差申请",
)
def create_approval(
    payload: ApprovalCreate,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """提交出差申请"""
    service = ApprovalService(db)
    try:
        record = service.create_application(
            user_id=payload.user_id,
            applicant_name=payload.applicant_name,
            destination=payload.destination,
            start_date=payload.start_date,
            end_date=payload.end_date,
            reason=payload.reason,
            trip_type=payload.trip_type,
            estimated_cost=payload.estimated_cost,
            approver=payload.approver,
            related_bookings=payload.related_bookings,
        )
        return _serialize(record)
    except InvalidApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get(
    "",
    response_model=ApprovalListResponse,
    summary="审批列表",
)
def list_approvals(
    user_id: Optional[str] = None,
    approval_status: Optional[str] = None,
    approver: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalListResponse:
    """查询审批列表(支持按用户/状态/审批人过滤)"""
    limit = min(limit, 200)
    service = ApprovalService(db)
    try:
        result = service.list_applications(
            user_id=user_id,
            approval_status=approval_status,
            approver=approver,
            offset=offset,
            limit=limit,
        )
    except InvalidApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    return ApprovalListResponse(
        total=result["total"],
        items=[_serialize(r) for r in result["items"]],
        offset=offset,
        limit=limit,
    )


@router.get(
    "/{record_id}",
    response_model=ApprovalResponse,
    summary="审批详情",
)
def get_approval(
    record_id: int,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """获取审批详情"""
    service = ApprovalService(db)
    try:
        return _serialize(service.get_application(record_id))
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{record_id}/approve",
    response_model=ApprovalResponse,
    summary="审批通过",
)
def approve(
    record_id: int,
    payload: ApprovalDecision,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """审批通过"""
    service = ApprovalService(db)
    try:
        record = service.approve(record_id, payload.approver, payload.comment)
        return _serialize(record)
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except InvalidApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/{record_id}/reject",
    response_model=ApprovalResponse,
    summary="审批驳回",
)
def reject(
    record_id: int,
    payload: ApprovalDecision,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """审批驳回"""
    service = ApprovalService(db)
    try:
        record = service.reject(record_id, payload.approver, payload.comment)
        return _serialize(record)
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except InvalidApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/{record_id}/cancel",
    response_model=ApprovalResponse,
    summary="申请人撤销",
)
def cancel(
    record_id: int,
    payload: ApprovalCancel,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """申请人撤销"""
    service = ApprovalService(db)
    try:
        record = service.cancel(record_id, payload.user_id)
        return _serialize(record)
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except InvalidApprovalStateError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post(
    "/sync",
    summary="同步钉钉审批状态（通过则自动扣费出票）",
)
def sync_dingtalk_approvals(
    user_id: Optional[str] = None,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> Dict[str, Any]:
    """查询钉钉审批单并推进本地待审批记录。

    - 传 user_id：仅同步该用户的待审批；
    - 不传：同步全部待审批（供运维/定时触发）。

    审批判定为通过的记录会自动从预存钱包扣费并将订单置为已支付。
    """
    from services.prebook_approval_service import PrebookApprovalService

    service = PrebookApprovalService(db)
    results = (
        service.sync_pending_for_user(user_id)
        if user_id else service.sync_all_pending()
    )
    summary = {"approved": 0, "rejected": 0, "pending": 0}
    for r in results:
        st = r.get("status")
        if st in summary:
            summary[st] += 1
    return {"synced": len(results), "summary": summary, "results": results}


@router.post(
    "/{record_id}/bookings",
    response_model=ApprovalResponse,
    summary="关联订单到审批",
)
def attach_booking(
    record_id: int,
    payload: AttachBookingRequest,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> ApprovalResponse:
    """将一个订单关联到审批申请"""
    service = ApprovalService(db)
    try:
        record = service.attach_booking(record_id, payload.booking_id)
        return _serialize(record)
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except (ValueError, InvalidApprovalStateError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get(
    "/{record_id}/bookings",
    response_model=BookingListResponse,
    summary="审批关联的订单列表",
)
def get_related_bookings(
    record_id: int,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> BookingListResponse:
    """获取审批关联的订单"""
    service = ApprovalService(db)
    try:
        bookings = service.get_related_bookings(record_id)
    except ApprovalNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    items = [_serialize_booking(b) for b in bookings]
    return BookingListResponse(
        total=len(items),
        items=items,
        offset=0,
        limit=len(items) or 0,
    )
