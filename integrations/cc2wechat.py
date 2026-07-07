"""
cc2wechat 微信桥接客户端

通过 HTTP 与 cc2wechat 服务通信,实现微信消息的发送/查询/格式化
"""
import os
import logging
from typing import Optional, Dict, Any

import httpx

from core.exceptions import BusinessTripException

logger = logging.getLogger(__name__)


class CC2WechatError(BusinessTripException):
    """cc2wechat 调用异常"""

    pass


class CC2WechatClient:
    """cc2wechat HTTP 客户端"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_token: Optional[str] = None,
        timeout: float = 10.0,
    ):
        """
        初始化客户端

        Args:
            base_url: cc2wechat 服务地址(默认从环境变量 CC2WECHAT_BASE_URL 读取)
            api_token: 鉴权 token(默认从环境变量 CC2WECHAT_TOKEN 读取)
            timeout: 请求超时时间(秒)
        """
        self.base_url = (base_url or os.getenv("CC2WECHAT_BASE_URL", "")).rstrip("/")
        self.api_token = api_token or os.getenv("CC2WECHAT_TOKEN", "")
        self.timeout = timeout

        if not self.base_url:
            logger.warning("cc2wechat 地址未配置,客户端为离线模式")

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def _post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.base_url:
            raise CC2WechatError("cc2wechat 服务地址未配置")

        url = f"{self.base_url}{path}"
        logger.debug(f"POST {url}: {payload}")

        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(url, json=payload, headers=self._headers())
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            logger.error(f"cc2wechat HTTP 错误: {e.response.status_code} {e.response.text}")
            raise CC2WechatError(
                f"cc2wechat HTTP {e.response.status_code}: {e.response.text}"
            )
        except httpx.HTTPError as e:
            logger.error(f"cc2wechat 网络错误: {str(e)}")
            raise CC2WechatError(f"cc2wechat 通信失败: {str(e)}")
        except ValueError as e:
            logger.error(f"cc2wechat 响应解析失败: {str(e)}")
            raise CC2WechatError(f"响应解析失败: {str(e)}")

    def send_text(self, user_id: str, content: str) -> Dict[str, Any]:
        """
        发送文本消息给指定用户

        Args:
            user_id: 微信用户标识
            content: 文本内容

        Returns:
            cc2wechat 响应
        """
        return self._post(
            "/api/messages/send",
            {"user_id": user_id, "type": "text", "content": content},
        )

    def send_markdown(self, user_id: str, content: str) -> Dict[str, Any]:
        """发送 Markdown 消息"""
        return self._post(
            "/api/messages/send",
            {"user_id": user_id, "type": "markdown", "content": content},
        )

    def health_check(self) -> bool:
        """健康检查,返回服务是否可用"""
        if not self.base_url:
            return False
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.get(f"{self.base_url}/health", headers=self._headers())
            return response.status_code == 200
        except httpx.HTTPError as e:
            logger.warning(f"cc2wechat 健康检查失败: {str(e)}")
            return False


_client: Optional[CC2WechatClient] = None


def get_cc2wechat_client() -> CC2WechatClient:
    """获取全局 cc2wechat 客户端单例"""
    global _client
    if _client is None:
        _client = CC2WechatClient()
    return _client
