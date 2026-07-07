"""对话历史模型"""
from sqlalchemy import Column, String, Text, Integer, TIMESTAMP, func, Index
from database.base import Base


class ConversationHistory(Base):
    """对话历史表"""

    __tablename__ = "conversation_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), nullable=False, comment="微信用户ID")
    session_id = Column(String(100), nullable=False, comment="会话ID")

    # 消息内容
    message_type = Column(
        String(20), nullable=False, comment="消息类型：user/assistant/system"
    )
    content = Column(Text, nullable=False, comment="消息内容")

    # 意图识别结果
    intent = Column(String(50), nullable=True, comment="识别的意图")
    entities = Column(Text, nullable=True, comment="提取的实体JSON")

    # 时间戳
    created_at = Column(TIMESTAMP, server_default=func.now(), comment="创建时间")

    # 复合索引
    __table_args__ = (
        Index("idx_user_session", "user_id", "session_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    def __repr__(self):
        return f"<ConversationHistory(id={self.id}, user_id={self.user_id}, type={self.message_type})>"
