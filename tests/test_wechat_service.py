"""
微信消息处理服务测试
"""
import pytest
from unittest.mock import MagicMock, patch
from sqlalchemy.orm import Session

from services.wechat_service import WechatService
from schemas.wechat import WechatIncomingMessage
from core.exceptions import AccountNotFoundError, AccountDisabledError, MeituanAPIError


class TestWechatService:
    """WechatService 测试"""

    @pytest.fixture
    def mock_db(self):
        return MagicMock(spec=Session)

    @pytest.fixture
    def mock_cc2wechat(self):
        return MagicMock()

    @pytest.fixture
    def service(self, mock_db, mock_cc2wechat):
        with patch("services.wechat_service.AccountService") as mock_acc_cls, patch(
            "services.wechat_service.MeituanService"
        ) as mock_meituan_cls:
            instance = WechatService(mock_db, cc2wechat=mock_cc2wechat)
            instance.account_service = mock_acc_cls.return_value
            instance.meituan_service = mock_meituan_cls.return_value
            yield instance

    def _msg(self, content: str, user_id: str = "u1") -> WechatIncomingMessage:
        return WechatIncomingMessage(
            user_id=user_id,
            message_type="text",
            content=content,
        )

    def test_account_not_found_returns_friendly_message(self, service, mock_cc2wechat):
        """账户不存在时应返回提示信息且不抛异常"""
        service.account_service.get_account.side_effect = AccountNotFoundError("not found")

        result = service.handle_incoming(self._msg("你好"))

        assert result.success is False
        assert "账户尚未开通" in result.reply
        assert result.error == "account_not_found"
        mock_cc2wechat.send_text.assert_called_once()

    def test_account_disabled_returns_friendly_message(self, service):
        """账户禁用时应返回提示信息"""
        service.account_service.get_account.side_effect = AccountDisabledError("disabled")

        result = service.handle_incoming(self._msg("你好"))

        assert result.success is False
        assert "禁用" in result.reply
        assert result.error == "account_disabled"

    def test_help_intent_returns_welcome(self, service):
        """help 意图应返回欢迎文本"""
        service.account_service.get_account.return_value = MagicMock(status=1)

        result = service.handle_incoming(self._msg("帮助"))

        assert result.success is True
        assert result.intent == "help"
        assert "出差助理" in result.reply

    def test_booking_list_intent_invokes_meituan_service(self, service):
        """booking_list 应调用 meituan_service.get_user_bookings"""
        service.account_service.get_account.return_value = MagicMock(status=1)
        service.meituan_service.get_user_bookings.return_value = []

        result = service.handle_incoming(self._msg("我的订单"))

        service.meituan_service.get_user_bookings.assert_called_once_with("u1", limit=5)
        assert result.success is True
        assert "没有任何预订记录" in result.reply

    def test_flight_search_intent_returns_prompt(self, service):
        """flight_search 缺少出发/目的地等信息时应返回追问"""
        service.account_service.get_account.return_value = MagicMock(status=1)

        result = service.handle_incoming(self._msg("帮我查机票"))

        assert result.intent == "flight_search"
        # 信息不完整时生成澄清追问（询问出发城市等）
        assert "出发城市" in result.reply or "目的地" in result.reply

    def test_session_id_generated_when_missing(self, service):
        """缺省 session_id 时服务端应自动生成"""
        service.account_service.get_account.return_value = MagicMock(status=1)

        result = service.handle_incoming(self._msg("帮助"))

        assert result.session_id
        assert len(result.session_id) >= 8

    def test_meituan_error_in_booking_list_returns_friendly_message(self, service):
        """booking_list 内部异常被兜底为友好提示（不向上抛为失败响应）"""
        service.account_service.get_account.return_value = MagicMock(status=1)
        service.meituan_service.get_user_bookings.side_effect = MeituanAPIError("超时")

        result = service.handle_incoming(self._msg("我的订单"))

        assert result.success is True
        assert "查询订单失败" in result.reply
