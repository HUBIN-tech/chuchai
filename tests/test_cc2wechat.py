"""
cc2wechat 客户端测试
"""
import pytest
from unittest.mock import patch, MagicMock
import httpx

from integrations.cc2wechat import CC2WechatClient, CC2WechatError


class TestCC2WechatClient:
    """CC2WechatClient 测试"""

    def test_send_text_without_base_url_raises(self):
        """未配置 base_url 时应抛出异常"""
        client = CC2WechatClient(base_url="", api_token="t")
        with pytest.raises(CC2WechatError):
            client.send_text("u1", "hello")

    @patch("integrations.cc2wechat.httpx.Client")
    def test_send_text_posts_payload(self, mock_client_cls):
        """send_text 应向正确的 endpoint POST 数据"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": True}
        mock_resp.raise_for_status.return_value = None

        mock_client = MagicMock()
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value.__enter__.return_value = mock_client

        client = CC2WechatClient(base_url="http://localhost:9000", api_token="abc")
        result = client.send_text("u1", "你好")

        assert result == {"ok": True}
        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        assert call_args[0][0] == "http://localhost:9000/api/messages/send"
        assert call_args[1]["json"] == {
            "user_id": "u1",
            "type": "text",
            "content": "你好",
        }
        assert call_args[1]["headers"]["Authorization"] == "Bearer abc"

    @patch("integrations.cc2wechat.httpx.Client")
    def test_http_error_wrapped(self, mock_client_cls):
        """HTTP 错误应被包装为 CC2WechatError"""
        mock_resp = MagicMock(status_code=500, text="boom")
        err = httpx.HTTPStatusError("err", request=MagicMock(), response=mock_resp)
        mock_resp.raise_for_status.side_effect = err

        mock_client = MagicMock()
        mock_client.post.return_value = mock_resp
        mock_client_cls.return_value.__enter__.return_value = mock_client

        client = CC2WechatClient(base_url="http://localhost:9000")
        with pytest.raises(CC2WechatError):
            client.send_text("u1", "你好")

    @patch("integrations.cc2wechat.httpx.Client")
    def test_health_check_returns_false_on_error(self, mock_client_cls):
        """健康检查在网络错误时返回 False"""
        mock_client = MagicMock()
        mock_client.get.side_effect = httpx.ConnectError("nope")
        mock_client_cls.return_value.__enter__.return_value = mock_client

        client = CC2WechatClient(base_url="http://localhost:9000")
        assert client.health_check() is False
