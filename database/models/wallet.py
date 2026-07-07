"""测试钱包模型"""
from sqlalchemy import Column, String, Integer, TIMESTAMP, func, Index, Text
from database.base import Base


class TestWallet(Base):
    """测试钱包表 - 用于模拟支付扣款"""

    __tablename__ = "test_wallets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), nullable=False, unique=True, comment="微信用户ID")

    # 余额信息（单位：分）
    balance = Column(Integer, nullable=False, default=1000000, comment="余额（分），默认10000元")
    currency = Column(String(10), default="CNY", comment="货币类型")

    # 状态
    status = Column(Integer, default=1, nullable=False, comment="状态：1-正常，0-冻结")

    # 审计字段
    created_at = Column(TIMESTAMP, server_default=func.now(), comment="创建时间")
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )

    # 索引
    __table_args__ = (
        Index("idx_wallet_user_id", "user_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return f"<TestWallet(user_id={self.user_id}, balance={self.balance})>"


class WalletTransaction(Base):
    """钱包交易记录表"""

    __tablename__ = "wallet_transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), nullable=False, comment="微信用户ID")

    # 交易信息
    transaction_type = Column(
        String(20), nullable=False, comment="交易类型：recharge/payment/refund"
    )
    amount = Column(Integer, nullable=False, comment="金额（分），正数为收入，负数为支出")
    balance_before = Column(Integer, nullable=False, comment="交易前余额（分）")
    balance_after = Column(Integer, nullable=False, comment="交易后余额（分）")

    # 关联信息
    booking_id = Column(Integer, nullable=True, comment="关联的预订记录ID")
    order_id = Column(String(100), nullable=True, comment="关联的美团订单号")

    # 描述
    description = Column(Text, nullable=True, comment="交易描述")

    # 审计字段
    created_at = Column(TIMESTAMP, server_default=func.now(), comment="创建时间")

    # 索引
    __table_args__ = (
        Index("idx_transaction_user_id", "user_id"),
        Index("idx_transaction_booking_id", "booking_id"),
        Index("idx_transaction_created_at", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return f"<WalletTransaction(id={self.id}, user_id={self.user_id}, amount={self.amount})>"
