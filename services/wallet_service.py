"""
钱包服务

提供测试钱包的余额查询、支付扣款、充值等功能
"""
import logging
from typing import Optional, List
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from database.models.wallet import TestWallet, WalletTransaction
from core.exceptions import BusinessTripException

logger = logging.getLogger(__name__)


class InsufficientBalanceError(BusinessTripException):
    """余额不足异常"""
    pass


class WalletNotFoundError(BusinessTripException):
    """钱包不存在异常"""
    pass


class WalletService:
    """钱包服务类"""

    def __init__(self, db: Session):
        self.db = db

    def get_or_create_wallet(self, user_id: str) -> TestWallet:
        """
        获取或创建用户钱包

        Args:
            user_id: 微信用户标识

        Returns:
            钱包对象
        """
        wallet = self.db.query(TestWallet).filter_by(user_id=user_id).first()

        if not wallet:
            # 预存扣费模式：新钱包初始余额为 0，余额由企业预存（recharge）产生
            wallet = TestWallet(
                user_id=user_id,
                balance=0,
                currency="CNY",
                status=1,
            )
            self.db.add(wallet)
            try:
                self.db.commit()
                self.db.refresh(wallet)
                logger.info(f"为用户 {user_id} 创建预存账户，初始余额: 0.00 元")
            except IntegrityError:
                self.db.rollback()
                # 可能并发创建，重新查询
                wallet = self.db.query(TestWallet).filter_by(user_id=user_id).first()

        return wallet

    def get_balance(self, user_id: str) -> int:
        """
        查询用户余额

        Args:
            user_id: 微信用户标识

        Returns:
            余额（分）
        """
        wallet = self.get_or_create_wallet(user_id)
        return wallet.balance

    def process_payment(
        self,
        user_id: str,
        amount: int,
        booking_id: Optional[int] = None,
        order_id: Optional[str] = None,
        description: Optional[str] = None,
    ) -> WalletTransaction:
        """
        处理支付扣款

        Args:
            user_id: 微信用户标识
            amount: 支付金额（分，正数）
            booking_id: 关联的预订记录ID
            order_id: 关联的美团订单号
            description: 交易描述

        Returns:
            交易记录对象

        Raises:
            InsufficientBalanceError: 余额不足
        """
        if amount <= 0:
            logger.error(f"支付金额无效: user={user_id}, amount={amount}")
            raise ValueError("支付金额必须大于0")

        wallet = self.get_or_create_wallet(user_id)

        logger.info(
            f"开始处理支付扣款: user={user_id}, amount={amount/100:.2f} 元, "
            f"current_balance={wallet.balance/100:.2f} 元, "
            f"booking_id={booking_id}, order_id={order_id}"
        )

        # 检查余额
        if wallet.balance < amount:
            logger.warning(
                f"用户余额不足: user={user_id}, required={amount/100:.2f} 元, "
                f"balance={wallet.balance/100:.2f} 元, shortage={(amount-wallet.balance)/100:.2f} 元"
            )
            raise InsufficientBalanceError(
                f"余额不足。需要 {amount/100:.2f} 元，当前余额 {wallet.balance/100:.2f} 元"
            )

        # 扣款
        balance_before = wallet.balance
        wallet.balance -= amount
        wallet.updated_at = datetime.now()

        # 记录交易
        transaction = WalletTransaction(
            user_id=user_id,
            transaction_type="payment",
            amount=-amount,  # 支出记为负数
            balance_before=balance_before,
            balance_after=wallet.balance,
            booking_id=booking_id,
            order_id=order_id,
            description=description or f"支付订单 {order_id or booking_id}",
        )

        try:
            self.db.add(transaction)
            self.db.commit()
            self.db.refresh(transaction)
            logger.info(
                f"支付扣款成功: user={user_id}, transaction_id={transaction.id}, "
                f"amount={amount/100:.2f} 元, balance_change={balance_before/100:.2f} -> "
                f"{wallet.balance/100:.2f} 元, booking_id={booking_id}"
            )
            return transaction
        except Exception as e:
            self.db.rollback()
            logger.error(
                f"支付扣款失败: user={user_id}, amount={amount/100:.2f} 元, "
                f"booking_id={booking_id}, error={str(e)}",
                exc_info=True
            )
            raise

    def process_refund(
        self,
        user_id: str,
        amount: int,
        booking_id: Optional[int] = None,
        order_id: Optional[str] = None,
        description: Optional[str] = None,
    ) -> WalletTransaction:
        """
        处理退款

        Args:
            user_id: 微信用户标识
            amount: 退款金额（分，正数）
            booking_id: 关联的预订记录ID
            order_id: 关联的美团订单号
            description: 交易描述

        Returns:
            交易记录对象
        """
        if amount <= 0:
            logger.error(f"退款金额无效: user={user_id}, amount={amount}")
            raise ValueError("退款金额必须大于0")

        wallet = self.get_or_create_wallet(user_id)

        logger.info(
            f"开始处理退款: user={user_id}, amount={amount/100:.2f} 元, "
            f"current_balance={wallet.balance/100:.2f} 元, "
            f"booking_id={booking_id}, order_id={order_id}"
        )

        # 退款
        balance_before = wallet.balance
        wallet.balance += amount
        wallet.updated_at = datetime.now()

        # 记录交易
        transaction = WalletTransaction(
            user_id=user_id,
            transaction_type="refund",
            amount=amount,  # 收入记为正数
            balance_before=balance_before,
            balance_after=wallet.balance,
            booking_id=booking_id,
            order_id=order_id,
            description=description or f"退款订单 {order_id or booking_id}",
        )

        try:
            self.db.add(transaction)
            self.db.commit()
            self.db.refresh(transaction)
            logger.info(
                f"退款成功: user={user_id}, transaction_id={transaction.id}, "
                f"amount={amount/100:.2f} 元, balance_change={balance_before/100:.2f} -> "
                f"{wallet.balance/100:.2f} 元, booking_id={booking_id}"
            )
            return transaction
        except Exception as e:
            self.db.rollback()
            logger.error(
                f"退款处理失败: user={user_id}, amount={amount/100:.2f} 元, "
                f"booking_id={booking_id}, error={str(e)}",
                exc_info=True
            )
            raise

    def recharge(
        self,
        user_id: str,
        amount: int,
        description: Optional[str] = None,
    ) -> WalletTransaction:
        """
        充值

        Args:
            user_id: 微信用户标识
            amount: 充值金额（分，正数）
            description: 交易描述

        Returns:
            交易记录对象
        """
        if amount <= 0:
            raise ValueError("充值金额必须大于0")

        wallet = self.get_or_create_wallet(user_id)

        balance_before = wallet.balance
        wallet.balance += amount
        wallet.updated_at = datetime.now()

        transaction = WalletTransaction(
            user_id=user_id,
            transaction_type="recharge",
            amount=amount,
            balance_before=balance_before,
            balance_after=wallet.balance,
            description=description or "钱包充值",
        )

        try:
            self.db.add(transaction)
            self.db.commit()
            self.db.refresh(transaction)
            logger.info(
                f"用户 {user_id} 充值成功: {amount/100:.2f} 元，"
                f"余额: {balance_before/100:.2f} -> {wallet.balance/100:.2f} 元"
            )
            return transaction
        except Exception as e:
            self.db.rollback()
            logger.error(f"充值处理失败: {str(e)}")
            raise

    def get_transaction_history(
        self,
        user_id: str,
        limit: int = 20,
    ) -> List[WalletTransaction]:
        """
        查询用户交易历史

        Args:
            user_id: 微信用户标识
            limit: 返回数量上限

        Returns:
            交易记录列表（按创建时间倒序）
        """
        return (
            self.db.query(WalletTransaction)
            .filter_by(user_id=user_id)
            .order_by(WalletTransaction.created_at.desc())
            .limit(limit)
            .all()
        )
