"""用户账户模型"""
from sqlalchemy import Column, String, Text, Integer, TIMESTAMP, func, Index
from database.base import Base


class UserAccount(Base):
    """用户账户表"""

    __tablename__ = "user_accounts"

    # 主键
    user_id = Column(String(50), primary_key=True, comment="微信用户标识")

    # 美团接口凭据（可选，按用户覆盖全局默认）：
    # 未配置时使用 .env 里的全局凭据（MEITUAN_ENTERPRISE_ID/ACCESS_KEY/SECRET_KEY）。
    # 企业ID 明文存储；accessKey/secretKey 经 AES-256 加密存储。
    meituan_enterprise_id = Column(
        String(64), nullable=True, comment="美团企业ID（留空则用全局默认）"
    )
    meituan_access_key_encrypted = Column(
        String(200), nullable=True, comment="美团accessKey（AES-256加密，留空则用全局默认）"
    )
    meituan_secret_key_encrypted = Column(
        String(200), nullable=True, comment="美团secretKey（AES-256加密，留空则用全局默认）"
    )

    # 钉钉 userid（用于预订前审批：查询该用户在钉钉的审批单状态）
    dingtalk_user_id = Column(String(64), nullable=True, comment="钉钉userid")

    # Claude配置（JSON格式存储）
    claude_config = Column(Text, nullable=True, comment="Claude配置JSON")

    # 账户状态
    status = Column(
        Integer, default=1, nullable=False, comment="状态：1-启用，0-禁用，-1-已删除"
    )

    # 用户偏好设置
    preferences = Column(Text, nullable=True, comment="用户偏好JSON（舱位、酒店星级等）")

    # 默认乘客信息（AES-256 加密的 JSON，含姓名/手机/证件，用于下单时填充 tourists/contact）
    traveler_profile_encrypted = Column(
        Text, nullable=True, comment="加密的默认乘客信息JSON"
    )

    # 审计字段
    created_at = Column(
        TIMESTAMP, server_default=func.now(), nullable=False, comment="创建时间"
    )
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="更新时间",
    )
    last_active_at = Column(TIMESTAMP, nullable=True, comment="最后活跃时间")

    # 索引
    __table_args__ = (
        Index("idx_status", "status"),
        Index("idx_last_active", "last_active_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return f"<UserAccount(user_id={self.user_id}, status={self.status})>"
