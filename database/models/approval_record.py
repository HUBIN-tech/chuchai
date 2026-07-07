"""审批申报记录模型"""
from sqlalchemy import Column, String, Text, Integer, TIMESTAMP, func, Index
from database.base import Base


class ApprovalRecord(Base):
    """出差审批申请记录表"""

    __tablename__ = "approval_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), nullable=False, comment="申请人微信用户ID")
    applicant_name = Column(String(50), nullable=False, comment="申请人姓名")

    # 出差信息
    trip_type = Column(
        String(20), nullable=False, default="business", comment="出差类型:business/training/visit"
    )
    destination = Column(String(100), nullable=False, comment="目的地")
    start_date = Column(String(20), nullable=False, comment="开始日期YYYY-MM-DD")
    end_date = Column(String(20), nullable=False, comment="结束日期YYYY-MM-DD")
    estimated_cost = Column(Integer, nullable=True, comment="预估费用(分)")
    reason = Column(Text, nullable=False, comment="出差事由")

    # 审批信息
    approver = Column(String(50), nullable=True, comment="审批人")
    approval_status = Column(
        String(20),
        nullable=False,
        default="pending",
        comment="审批状态:pending/approved/rejected/cancelled",
    )
    approval_comment = Column(Text, nullable=True, comment="审批意见")
    approved_at = Column(TIMESTAMP, nullable=True, comment="审批时间")

    # 外部审批实例号（钉钉审批 instanceId / processInstanceId），用于对账与去重
    external_instance_id = Column(
        String(128), nullable=True, comment="钉钉审批实例号"
    )

    # 关联订单(JSON数组,记录关联的booking_records id)
    related_bookings = Column(Text, nullable=True, comment="关联订单ID列表JSON")

    # 审计字段
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False, comment="创建时间")
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="更新时间",
    )

    __table_args__ = (
        Index("idx_approval_user_id", "user_id"),
        Index("idx_approval_status", "approval_status"),
        Index("idx_approval_created_at", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return (
            f"<ApprovalRecord(id={self.id}, user_id={self.user_id}, "
            f"status={self.approval_status})>"
        )
