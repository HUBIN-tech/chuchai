"""
订单管理 API 路由

提供订单查询、订单列表、订单状态更新等接口
"""
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from core.deps import get_db
from database.models.booking_record import BookingRecord
from services.payment_service import PaymentService
from services.booking_orchestrator import BookingOrchestrator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


class OrderDetailResponse(BaseModel):
    """订单详情响应"""
    id: int
    user_id: str
    booking_type: str
    order_id: Optional[str]
    order_status: str
    booking_detail: str
    total_price: Optional[int]
    payment_url: Optional[str]
    payment_status: str
    created_at: Optional[str]
    updated_at: Optional[str]


class OrderListResponse(BaseModel):
    """订单列表响应"""
    total: int
    items: List[OrderDetailResponse]


class OrderPaymentRequest(BaseModel):
    """订单支付请求"""
    auto_pay: bool = Field(default=True, description="是否自动从钱包扣款")


class OrderPaymentResponse(BaseModel):
    """订单支付响应"""
    success: bool
    paid: bool
    transaction_id: Optional[int] = None
    amount: Optional[int] = None
    balance: Optional[int] = None
    message: str


class OrderCancelResponse(BaseModel):
    """订单取消响应"""
    success: bool
    order_status: str
    payment_status: str
    refunded: bool = False
    balance: Optional[int] = None
    message: str


@router.get(
    "/{order_id}",
    response_model=OrderDetailResponse,
    summary="查询订单详情",
)
def get_order(
    order_id: int,
    user_id: str = Query(..., description="微信用户标识"),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """查询指定订单的详细信息"""
    booking = (
        db.query(BookingRecord)
        .filter_by(id=order_id, user_id=user_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="订单不存在或无权访问",
        )

    return OrderDetailResponse(
        id=booking.id,
        user_id=booking.user_id,
        booking_type=booking.booking_type,
        order_id=booking.order_id,
        order_status=booking.order_status,
        booking_detail=booking.booking_detail or "{}",
        total_price=booking.total_price,
        payment_url=booking.payment_url,
        payment_status=booking.payment_status,
        created_at=booking.created_at.isoformat() if booking.created_at else None,
        updated_at=booking.updated_at.isoformat() if booking.updated_at else None,
    )


@router.get(
    "",
    response_model=OrderListResponse,
    summary="查询订单列表",
)
def list_orders(
    user_id: str = Query(..., description="微信用户标识"),
    booking_type: Optional[str] = Query(None, description="订单类型筛选"),
    payment_status: Optional[str] = Query(None, description="支付状态筛选"),
    limit: int = Query(20, ge=1, le=100, description="每页数量"),
    offset: int = Query(0, ge=0, description="偏移量"),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    """查询用户订单列表，支持分页和筛选"""
    query = db.query(BookingRecord).filter_by(user_id=user_id)

    # 筛选条件
    if booking_type:
        query = query.filter_by(booking_type=booking_type)
    if payment_status:
        query = query.filter_by(payment_status=payment_status)

    # 按创建时间倒序
    query = query.order_by(BookingRecord.created_at.desc())

    # 总数
    total = query.count()

    # 分页
    bookings = query.offset(offset).limit(limit).all()

    items = [
        OrderDetailResponse(
            id=b.id,
            user_id=b.user_id,
            booking_type=b.booking_type,
            order_id=b.order_id,
            order_status=b.order_status,
            booking_detail=b.booking_detail or "{}",
            total_price=b.total_price,
            payment_url=b.payment_url,
            payment_status=b.payment_status,
            created_at=b.created_at.isoformat() if b.created_at else None,
            updated_at=b.updated_at.isoformat() if b.updated_at else None,
        )
        for b in bookings
    ]

    return OrderListResponse(total=total, items=items)


@router.post(
    "/{order_id}/pay",
    response_model=OrderPaymentResponse,
    summary="支付订单",
)
def pay_order(
    order_id: int,
    user_id: str = Query(..., description="微信用户标识"),
    payload: OrderPaymentRequest = OrderPaymentRequest(),
    db: Session = Depends(get_db),
) -> OrderPaymentResponse:
    """
    处理订单支付

    - auto_pay=True: 自动从钱包扣款
    - auto_pay=False: 仅返回支付信息
    """
    # 查询订单
    booking = (
        db.query(BookingRecord)
        .filter_by(id=order_id, user_id=user_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="订单不存在或无权访问",
        )

    # 处理支付
    payment_service = PaymentService(db)

    try:
        result = payment_service.process_booking_payment(
            user_id=user_id,
            booking_record=booking,
            auto_pay=payload.auto_pay,
        )

        return OrderPaymentResponse(**result)

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.error(f"订单支付失败: order_id={order_id}, error={str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"支付处理失败: {str(e)}",
        )


@router.post(
    "/{order_id}/cancel",
    response_model=OrderCancelResponse,
    summary="取消订单",
)
def cancel_order(
    order_id: int,
    user_id: str = Query(..., description="微信用户标识"),
    db: Session = Depends(get_db),
) -> OrderCancelResponse:
    """
    取消订单：已支付订单自动退款回钱包，订单状态置为 cancelled。

    复用 booking_orchestrator.handle_cancel，与微信对话端取消逻辑保持一致。
    """
    booking = (
        db.query(BookingRecord)
        .filter_by(id=order_id, user_id=user_id)
        .first()
    )
    if not booking:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="订单不存在或无权访问",
        )

    orchestrator = BookingOrchestrator(db)
    result = orchestrator.handle_cancel(user_id, booking)

    if not result.success:
        # 已取消等冲突场景返回 409，其余按业务错误返回 400
        code = (
            status.HTTP_409_CONFLICT
            if result.error_code == "already_cancelled"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=result.message)

    return OrderCancelResponse(
        success=True,
        order_status=booking.order_status,
        payment_status=booking.payment_status,
        refunded=booking.payment_status == "refunded",
        balance=result.balance_after,
        message=result.message,
    )


@router.get(
    "/{order_id}/payment-status",
    summary="查询订单支付状态",
)
def get_payment_status(
    order_id: int,
    user_id: str = Query(..., description="微信用户标识"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """查询订单支付状态"""
    payment_service = PaymentService(db)

    try:
        return payment_service.get_payment_status(order_id, user_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )

