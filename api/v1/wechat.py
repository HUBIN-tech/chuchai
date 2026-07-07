"""
微信回调 API 路由

接收 cc2wechat 转发的微信用户消息,交由 wechat_service 处理
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from config import settings
from core.deps import get_db
from services.wechat_service import WechatService
from schemas.wechat import WechatIncomingMessage, WechatProcessResult

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/wechat", tags=["wechat"])

# 仅在未配置入站令牌时告警一次，避免每次请求刷屏
_inbound_auth_warned = False


def verify_wechat_source(
    x_cc2wechat_token: Optional[str] = Header(default=None, alias="X-CC2Wechat-Token"),
) -> None:
    """校验微信入站消息来源。

    cc2wechat 转发消息时应在 X-CC2Wechat-Token 头携带 settings.WECHAT_INBOUND_TOKEN。
    未配置令牌时放行（开发模式）但记录告警；配置后令牌缺失或不匹配返回 401。
    """
    expected = settings.WECHAT_INBOUND_TOKEN
    if not expected:
        global _inbound_auth_warned
        if not _inbound_auth_warned:
            logger.warning(
                "WECHAT_INBOUND_TOKEN 未配置，/api/v1/wechat/incoming 未启用来源鉴权（开发模式）"
            )
            _inbound_auth_warned = True
        return
    if not x_cc2wechat_token or x_cc2wechat_token != expected:
        logger.warning("微信入站消息来源令牌校验失败")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的来源令牌",
        )


@router.post(
    "/incoming",
    response_model=WechatProcessResult,
    summary="处理微信入站消息",
    dependencies=[Depends(verify_wechat_source)],
)
def receive_message(
    message: WechatIncomingMessage,
    db: Session = Depends(get_db),
) -> WechatProcessResult:
    """
    接收 cc2wechat 推送的微信消息

    流程:
    1. 校验账户状态
    2. 识别意图(简易关键词,后续接入Claude)
    3. 调用业务服务执行查询/预订
    4. 持久化对话历史并通过 cc2wechat 下发回执
    """
    service = WechatService(db)
    try:
        return service.handle_incoming(message)
    except Exception as e:
        logger.exception("处理微信消息失败")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"处理消息失败: {str(e)}",
        )


@router.get("/health", summary="cc2wechat 健康检查")
def wechat_health(db: Session = Depends(get_db)) -> dict:
    """检查 cc2wechat 服务连通性"""
    service = WechatService(db)
    available = service.cc2wechat.health_check()
    return {"cc2wechat_available": available}
