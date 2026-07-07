"""微信消息相关的 Pydantic 数据模型"""
from typing import Optional, Literal, Dict, Any
from pydantic import BaseModel, Field


class WechatIncomingMessage(BaseModel):
    """微信入站消息（cc2wechat 推送格式）"""

    user_id: str = Field(..., min_length=1, max_length=50, description="微信用户标识")
    message_type: Literal["text", "image", "voice", "event"] = Field(
        "text", description="消息类型"
    )
    content: str = Field(..., description="消息内容")
    session_id: Optional[str] = Field(None, description="会话ID,缺省时由服务端生成")
    timestamp: Optional[int] = Field(None, description="客户端时间戳")
    raw: Optional[Dict[str, Any]] = Field(None, description="原始消息体,便于排查")


class WechatReplyMessage(BaseModel):
    """微信出站消息"""

    user_id: str
    content: str
    message_type: Literal["text", "markdown"] = "text"


class WechatProcessResult(BaseModel):
    """微信消息处理结果"""

    success: bool = True
    user_id: str
    session_id: str
    intent: Optional[str] = None
    reply: Optional[str] = None
    error: Optional[str] = None
