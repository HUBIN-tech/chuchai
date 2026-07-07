"""
订单查询 API 路由

提供订单列表、详情、状态更新等管理接口
"""
import json
import logging
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_admin
from database.models.booking_record import BookingRecord
from services.meituan_service import MeituanService
from schemas.booking import (
    BookingResponse,
    BookingListResponse,
    BookingStatusUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/bookings", tags=["bookings"])


def _serialize(record: BookingRecord) -> BookingResponse:
    """ORM对象转响应模型,自动反序列化 booking_detail JSON"""
    detail = None
    if record.booking_detail:
        try:
            detail = json.loads(record.booking_detail)
        except json.JSONDecodeError:
            logger.warning(f"订单 {record.id} booking_detail 解析失败")

    return BookingResponse(
        id=record.id,
        user_id=record.user_id,
        booking_type=record.booking_type,
        order_id=record.order_id,
        order_status=record.order_status,
        booking_detail=detail,
        total_price=record.total_price,
        currency=record.currency,
        payment_url=record.payment_url,
        payment_status=record.payment_status,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get(
    "",
    response_model=BookingListResponse,
    summary="订单列表",
)
def list_bookings(
    user_id: Optional[str] = None,
    booking_type: Optional[str] = None,
    order_status: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> BookingListResponse:
    """
    查询订单列表

    支持按用户/类型/状态过滤
    """
    limit = min(limit, 200)
    query = db.query(BookingRecord)

    if user_id:
        query = query.filter_by(user_id=user_id)
    if booking_type:
        query = query.filter_by(booking_type=booking_type)
    if order_status:
        query = query.filter_by(order_status=order_status)

    total = query.count()
    items = (
        query.order_by(BookingRecord.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return BookingListResponse(
        total=total,
        items=[_serialize(r) for r in items],
        offset=offset,
        limit=limit,
    )


@router.get(
    "/{record_id}",
    response_model=BookingResponse,
    summary="订单详情",
)
def get_booking(
    record_id: int,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> BookingResponse:
    """根据ID获取订单详情"""
    record = db.query(BookingRecord).filter_by(id=record_id).first()
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"订单不存在: id={record_id}"
        )
    return _serialize(record)


@router.patch(
    "/{record_id}",
    response_model=BookingResponse,
    summary="更新订单状态",
)
def update_booking(
    record_id: int,
    payload: BookingStatusUpdate,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> BookingResponse:
    """更新订单状态/支付状态/订单号"""
    service = MeituanService(db)
    try:
        record = service.update_booking_status(
            record_id=record_id,
            order_status=payload.order_status,
            payment_status=payload.payment_status,
            order_id=payload.order_id,
        )
        return _serialize(record)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
