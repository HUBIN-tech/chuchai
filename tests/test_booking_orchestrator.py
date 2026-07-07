"""
BookingOrchestrator 单元测试
"""
import json
import pytest
from unittest.mock import MagicMock, patch
from sqlalchemy.orm import Session

from services.booking_orchestrator import BookingOrchestrator, BookingResult
from database.models.booking_record import BookingRecord
from core.exceptions import BusinessTripException, MeituanAPIError


@pytest.fixture
def orchestrator(mock_db):
    with (
        patch("services.booking_orchestrator.AccountService") as mock_acc,
        patch("services.booking_orchestrator.MeituanService") as mock_meituan,
        patch("services.booking_orchestrator.PaymentService") as mock_pay,
    ):
        orch = BookingOrchestrator(mock_db)
        orch.account_service = mock_acc.return_value
        orch.meituan_service = mock_meituan.return_value
        orch.payment_service = mock_pay.return_value
        yield orch


def _booking(payment_status="unpaid", total_price=58000, order_id="TN001") -> BookingRecord:
    r = MagicMock(spec=BookingRecord)
    r.id = 1
    r.user_id = "u1"
    r.order_id = order_id
    r.total_price = total_price
    r.payment_status = payment_status
    r.booking_type = "flight"
    return r


class TestHandleSearch:

    def test_unsupported_intent_returns_error(self, orchestrator):
        result = orchestrator.handle_search("u1", "unknown_intent", {})
        assert result.success is False
        assert result.error_code == "unsupported_intent"

    def test_missing_required_params_returns_error(self, orchestrator):
        result = orchestrator.handle_search("u1", "flight_search", {"departure_city": "深圳"})
        assert result.success is False
        assert result.error_code == "missing_params"
        assert "目的地城市" in result.message or "arrival_city" in result.message

    def test_meituan_api_error_returns_error(self, orchestrator):
        orchestrator.meituan_service.search.side_effect = MeituanAPIError("超时")
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_search("u1", "flight_search", params)
        assert result.success is False
        assert result.error_code == "meituan_error"

    def test_successful_search_returns_formatted_message(self, orchestrator):
        orchestrator.meituan_service.search.return_value = {
            "result": {
                "items": [
                    {"flightNo": "CA123", "departureTime": "08:00", "arrivalTime": "11:00", "price": 580},
                    {"flightNo": "MU456", "departureTime": "12:00", "arrivalTime": "15:00", "price": 620},
                ]
            }
        }
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_search("u1", "flight_search", params)
        assert result.success is True
        assert result.action == "search"
        assert "CA123" in result.message
        assert len(result.search_items) == 2

    def test_empty_search_result_returns_no_result_message(self, orchestrator):
        orchestrator.meituan_service.search.return_value = {"result": {"items": []}}
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_search("u1", "flight_search", params)
        assert result.success is True
        assert "没有找到" in result.message


class TestHandleBooking:

    def test_no_traveler_profile_returns_error(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = None
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_booking("u1", "flight_booking", params)
        assert result.success is False
        assert result.error_code == "no_traveler_profile"

    def test_missing_params_returns_error(self, orchestrator):
        result = orchestrator.handle_booking("u1", "flight_booking", {"departure_city": "深圳"})
        assert result.success is False
        assert result.error_code == "missing_params"

    def test_booking_without_autopay_returns_pending_message(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = {
            "name": "张三", "mobile": "13800000000", "cert_type": "id", "cert_no": "123456"
        }
        mock_record = _booking()
        orchestrator.meituan_service.book.return_value = mock_record
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_booking("u1", "flight_booking", params, auto_pay=False)
        assert result.success is True
        assert result.action == "book"
        assert "支付订单" in result.message
        assert result.booking_record is mock_record

    def test_booking_with_autopay_triggers_payment(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = {
            "name": "张三", "mobile": "13800000000"
        }
        mock_record = _booking()
        orchestrator.meituan_service.book.return_value = mock_record
        orchestrator.payment_service.process_booking_payment.return_value = {
            "paid": True, "balance": 942000,
            "message": "支付成功",
        }
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_booking("u1", "flight_booking", params, auto_pay=True)
        assert result.success is True
        assert result.action == "book"
        assert "支付成功" in result.message
        orchestrator.payment_service.process_booking_payment.assert_called_once()

    def test_booking_api_error_returns_failure(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = {"name": "张三", "mobile": "138"}
        orchestrator.meituan_service.book.side_effect = BusinessTripException("接口超时")
        params = {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"}
        result = orchestrator.handle_booking("u1", "flight_booking", params)
        assert result.success is False
        assert result.error_code == "booking_failed"


class TestHandlePayment:

    def test_already_paid_returns_error(self, orchestrator):
        record = _booking(payment_status="paid")
        result = orchestrator.handle_payment("u1", record)
        assert result.success is False
        assert result.error_code == "already_paid"

    def test_successful_payment(self, orchestrator):
        record = _booking(payment_status="unpaid")
        orchestrator.payment_service.process_booking_payment.return_value = {
            "paid": True, "balance": 942000, "message": "支付成功",
        }
        result = orchestrator.handle_payment("u1", record)
        assert result.success is True
        assert result.action == "pay"
        assert "支付成功" in result.message
        assert result.balance_after == 942000

    def test_insufficient_balance(self, orchestrator):
        record = _booking(payment_status="unpaid")
        orchestrator.payment_service.process_booking_payment.return_value = {
            "paid": False, "balance": 10000, "message": "余额不足",
        }
        result = orchestrator.handle_payment("u1", record)
        assert result.success is False
        assert result.error_code == "insufficient_balance"
        assert "充值" in result.message


class TestLoadTraveler:

    def test_single_dict_profile(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = {
            "name": "张三", "mobile": "13800000000"
        }
        tourists, contact = orchestrator._load_traveler("u1")
        assert len(tourists) == 1
        assert contact["mobile"] == "13800000000"

    def test_list_profile(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = [
            {"name": "张三", "mobile": "138"},
            {"name": "李四", "mobile": "139"},
        ]
        tourists, contact = orchestrator._load_traveler("u1")
        assert len(tourists) == 2
        assert contact["name"] == "张三"

    def test_none_profile_returns_empty(self, orchestrator):
        orchestrator.account_service.get_traveler_profile.return_value = None
        tourists, contact = orchestrator._load_traveler("u1")
        assert tourists == []
        assert contact == {}
