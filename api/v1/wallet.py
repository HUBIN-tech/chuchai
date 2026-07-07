"""
钱包管理 API 路由

提供钱包余额查询、交易记录、充值等接口
"""
import logging
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_admin
from services.wallet_service import WalletService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/wallet", tags=["wallet"])


class BalanceResponse(BaseModel):
    """余额响应"""
    user_id: str
    balance: int  # 分
    currency: str
    status: int


class RechargeRequest(BaseModel):
    """充值请求"""
    user_id: str
    amount: int  # 分
    description: Optional[str] = None


class TransactionResponse(BaseModel):
    """交易记录响应"""
    id: int
    user_id: str
    transaction_type: str
    amount: int
    balance_before: int
    balance_after: int
    booking_id: Optional[int]
    order_id: Optional[str]
    description: Optional[str]
    created_at: str


@router.get(
    "/{user_id}/balance",
    response_model=BalanceResponse,
    summary="查询余额",
)
def get_balance(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> BalanceResponse:
    """查询用户钱包余额"""
    service = WalletService(db)
    wallet = service.get_or_create_wallet(user_id)

    return BalanceResponse(
        user_id=wallet.user_id,
        balance=wallet.balance,
        currency=wallet.currency,
        status=wallet.status,
    )


@router.get(
    "/{user_id}/transactions",
    summary="查询交易记录",
)
def get_transactions(
    user_id: str,
    limit: int = 20,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
):
    """查询用户交易记录"""
    service = WalletService(db)
    transactions = service.get_transaction_history(user_id, limit=limit)

    return {
        "total": len(transactions),
        "items": [
            TransactionResponse(
                id=t.id,
                user_id=t.user_id,
                transaction_type=t.transaction_type,
                amount=t.amount,
                balance_before=t.balance_before,
                balance_after=t.balance_after,
                booking_id=t.booking_id,
                order_id=t.order_id,
                description=t.description,
                created_at=t.created_at.isoformat() if t.created_at else "",
            )
            for t in transactions
        ],
    }


@router.post(
    "/recharge",
    summary="预存充值",
)
def recharge(
    payload: RechargeRequest,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
):
    """企业预存充值接口（管理员为用户账户预存余额，用于后续扣费）"""
    service = WalletService(db)

    try:
        transaction = service.recharge(
            user_id=payload.user_id,
            amount=payload.amount,
            description=payload.description,
        )

        return {
            "success": True,
            "message": f"充值成功: {payload.amount/100:.2f} 元",
            "transaction_id": transaction.id,
            "balance": transaction.balance_after,
        }
    except Exception as e:
        logger.error(f"充值失败: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"充值失败: {str(e)}",
        )
