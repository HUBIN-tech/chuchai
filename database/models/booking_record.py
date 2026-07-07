"""预订记录模型"""
from sqlalchemy import Column, String, Text, Integer, TIMESTAMP, func, Index
from database.base import Base


class BookingRecord(Base):
    """预订记录表"""

    __tablename__ = "booking_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), nullable=False, comment="微信用户ID")
    booking_type = Column(
        String(20), nullable=False, comment="类型：flight/hotel/train/ticket"
    )

    # 订单信息
    order_id = Column(String(100), nullable=True, comment="美团订单号")
    order_status = Column(
        String(20), nullable=False, default="pending", comment="订单状态"
    )

    # 预订详情（JSON格式）
    booking_detail = Column(Text, nullable=False, comment="预订详情JSON")

    # 价格信息
    total_price = Column(Integer, nullable=True, comment="总价（分）")
    currency = Column(String(10), default="CNY", comment="货币类型")

    # 支付信息
    payment_url = Column(String(500), nullable=True, comment="支付链接")
    payment_status = Column(
        String(20), default="unpaid", comment="支付状态：unpaid/paid/cancelled"
    )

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
        Index("idx_booking_user_id", "user_id"),
        Index("idx_booking_order_id", "order_id"),
        Index("idx_booking_created_at", "created_at"),
        Index("idx_booking_type", "booking_type"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return f"<BookingRecord(id={self.id}, user_id={self.user_id}, type={self.booking_type})>"
