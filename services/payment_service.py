"""
支付处理服务

整合预订记录、钱包扣款的完整支付流程
"""
import logging
from typing import Optional, Dict, Any
from datetime import datetime
from sqlalchemy.orm import Session

from services.wallet_service import WalletService, InsufficientBalanceError
from database.models.booking_record import BookingRecord

logger = logging.getLogger(__name__)


class PaymentService:
    """支付处理服务"""

    def __init__(self, db: Session):
        self.db = db
        self.wallet_service = WalletService(db)

    def process_booking_payment(
        self,
        user_id: str,
        booking_record: BookingRecord,
        auto_pay: bool = True,
    ) -> Dict[str, Any]:
        """
        处理预订的支付流程

        Args:
            user_id: 微信用户标识
            booking_record: 预订记录对象
            auto_pay: 是否自动从钱包扣款（默认True）

        Returns:
            支付结果字典
            {
                "success": bool,
                "paid": bool,
                "transaction_id": int,  # 交易记录ID
                "balance": int,  # 支付后余额（分）
                "message": str,
            }

        Raises:
            ValueError: 预订记录无效或已支付
        """
        # 校验预订记录
        if booking_record.user_id != user_id:
            raise ValueError("预订记录不属于该用户")

        if booking_record.payment_status == "paid":
            return {
                "success": False,
                "paid": False,
                "message": "该订单已支付",
            }

        if not booking_record.total_price or booking_record.total_price <= 0:
            raise ValueError("订单金额无效")

        amount = booking_record.total_price

        # 如果不自动支付，只返回支付信息
        if not auto_pay:
            wallet = self.wallet_service.get_or_create_wallet(user_id)
            return {
                "success": True,
                "paid": False,
                "amount": amount,
                "balance": wallet.balance,
                "payment_url": booking_record.payment_url,
                "message": f"订单待支付，金额 {amount/100:.2f} 元",
            }

        # 自动支付流程
        try:
            logger.info(
                f"开始处理支付: user_id={user_id}, booking_id={booking_record.id}, "
                f"order_id={booking_record.order_id}, amount={amount/100:.2f} 元"
            )

            # 从钱包扣款
            transaction = self.wallet_service.process_payment(
                user_id=user_id,
                amount=amount,
                booking_id=booking_record.id,
                order_id=booking_record.order_id,
                description=f"支付{booking_record.booking_type}订单",
            )

            # 更新预订记录的支付状态
            booking_record.payment_status = "paid"
            booking_record.order_status = "confirmed"
            booking_record.updated_at = datetime.now()

            self.db.commit()
            self.db.refresh(booking_record)

            logger.info(
                f"订单支付成功: booking_id={booking_record.id}, "
                f"user={user_id}, amount={amount/100:.2f} 元, "
                f"transaction_id={transaction.id}, "
                f"balance={transaction.balance_after/100:.2f} 元"
            )

            return {
                "success": True,
                "paid": True,
                "transaction_id": transaction.id,
                "booking_id": booking_record.id,
                "amount": amount,
                "balance": transaction.balance_after,
                "message": f"支付成功！已扣款 {amount/100:.2f} 元，余额 {transaction.balance_after/100:.2f} 元",
            }

        except InsufficientBalanceError as e:
            logger.warning(
                f"余额不足: user={user_id}, booking_id={booking_record.id}, "
                f"amount={amount/100:.2f} 元, error={str(e)}"
            )
            wallet = self.wallet_service.get_or_create_wallet(user_id)
            return {
                "success": False,
                "paid": False,
                "amount": amount,
                "balance": wallet.balance,
                "payment_url": booking_record.payment_url,
                "message": str(e),
            }

        except Exception as e:
            self.db.rollback()
            logger.error(
                f"支付处理失败: user={user_id}, booking_id={booking_record.id}, "
                f"amount={amount/100:.2f} 元, error={str(e)}",
                exc_info=True
            )
            return {
                "success": False,
                "paid": False,
                "message": f"支付处理失败: {str(e)}",
            }

    def get_payment_status(self, booking_id: int, user_id: str) -> Dict[str, Any]:
        """
        查询订单支付状态

        Args:
            booking_id: 预订记录ID
            user_id: 微信用户标识

        Returns:
            支付状态信息
        """
        try:
            booking = (
                self.db.query(BookingRecord)
                .filter_by(id=booking_id, user_id=user_id)
                .first()
            )

            if not booking:
                logger.warning(f"订单不存在: booking_id={booking_id}, user_id={user_id}")
                raise ValueError("订单不存在或无权访问")

            logger.debug(
                f"查询订单状态: booking_id={booking_id}, "
                f"payment_status={booking.payment_status}, "
                f"order_status={booking.order_status}"
            )

            return {
                "booking_id": booking.id,
                "order_id": booking.order_id,
                "payment_status": booking.payment_status,
                "order_status": booking.order_status,
                "total_price": booking.total_price,
                "payment_url": booking.payment_url,
                "created_at": booking.created_at.isoformat() if booking.created_at else None,
                "updated_at": booking.updated_at.isoformat() if booking.updated_at else None,
            }

        except ValueError:
            raise
        except Exception as e:
            logger.error(
                f"查询支付状态失败: booking_id={booking_id}, "
                f"user_id={user_id}, error={str(e)}",
                exc_info=True
            )
            raise ValueError(f"查询订单状态失败: {str(e)}")
