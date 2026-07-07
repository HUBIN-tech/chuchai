"""美团业务服务层测试

覆盖：搜索走用户专属客户端、下单记录落库与用户隔离、异常账户/类型校验。
搜索类测试 mock 掉 get_meituan_client，避免真实 CLI 调用。
"""
import pytest
from unittest.mock import MagicMock, patch

from services.meituan_service import MeituanService, SUPPORTED_BOOKING_TYPES
from database.models.user_account import UserAccount
from database.models.booking_record import BookingRecord
from core.exceptions import AccountDisabledError


def _make_service(db) -> MeituanService:
    # 传入 mock wallet_service，避免真实 WalletService 依赖
    return MeituanService(db, wallet_service=MagicMock())


def _add_account(db, user_id="test_user_001", status=1) -> UserAccount:
    acc = UserAccount(
        user_id=user_id,
        meituan_enterprise_id="mt_ent",
        meituan_access_key_encrypted="eA==",
        meituan_secret_key_encrypted="eA==",
        status=status,
    )
    db.add(acc)
    db.flush()
    return acc


class TestMeituanService:

    def test_supported_booking_types_includes_main_services(self):
        for t in ("flight", "hotel", "train", "ticket", "cruise", "holiday"):
            assert t in SUPPORTED_BOOKING_TYPES

    def test_search_flight_uses_user_client(self, db_session):
        _add_account(db_session)
        svc = _make_service(db_session)
        mock_client = MagicMock()
        mock_client.search_flight.return_value = {"success": True, "result": {}}

        with patch.object(svc.account_service, "get_meituan_client", return_value=mock_client), \
             patch.object(svc.account_service, "update_last_active"):
            svc.search_flight("test_user_001", "深圳", "北京", "2026-07-01")

        mock_client.search_flight.assert_called_once()

    def test_search_hotel_passes_filters(self, db_session):
        _add_account(db_session)
        svc = _make_service(db_session)
        mock_client = MagicMock()
        mock_client.search_hotel.return_value = {"success": True}

        with patch.object(svc.account_service, "get_meituan_client", return_value=mock_client), \
             patch.object(svc.account_service, "update_last_active"):
            svc.search_hotel(
                "test_user_001", "北京", "2026-07-01", "2026-07-02",
                keyword="王府井", star_level="5",
            )

        _, kwargs = mock_client.search_hotel.call_args
        assert kwargs["keyword"] == "王府井"
        assert kwargs["star_level"] == "5"

    def test_record_booking_persists_to_db(self, db_session):
        _add_account(db_session)
        svc = _make_service(db_session)

        rec = svc.record_booking(
            user_id="test_user_001",
            booking_type="flight",
            booking_detail={"departure_city": "深圳"},
            order_id="MT001",
            total_price=58000,
        )

        assert rec.id is not None
        assert rec.order_id == "MT001"
        assert db_session.query(BookingRecord).filter_by(id=rec.id).first() is not None

    def test_record_booking_rejects_unknown_type(self, db_session):
        svc = _make_service(db_session)
        with pytest.raises(ValueError):
            svc.record_booking("test_user_001", "spaceship", {"a": 1})

    def test_record_booking_rejects_disabled_account(self, db_session):
        _add_account(db_session, user_id="disabled_user", status=0)
        svc = _make_service(db_session)
        with pytest.raises(AccountDisabledError):
            svc.record_booking("disabled_user", "flight", {"a": 1})

    def test_get_booking_enforces_user_isolation(self, db_session):
        _add_account(db_session, user_id="owner")
        svc = _make_service(db_session)
        rec = svc.record_booking("owner", "flight", {"a": 1}, order_id="MT-OWN")

        with pytest.raises(ValueError):
            svc.get_booking(rec.id, "someone_else")

        got = svc.get_booking(rec.id, "owner")
        assert got.id == rec.id
