"""
P0 修复验证测试

覆盖：
- OPT-02: cancel_booking 取消订单（含退款）
- OPT-03: 搜索结果跨轮次选择（序号解析、标识抽取、选择改写）
- OPT-04: 微信入站接口来源鉴权
"""
import pytest
from unittest.mock import MagicMock
from fastapi import HTTPException
from fastapi.testclient import TestClient

from main import app
from core.deps import get_db
from services.wechat_service import WechatService
from services.booking_orchestrator import BookingOrchestrator
from services.account_service import AccountService
from services.intent_service import IntentService
from api.v1.wechat import verify_wechat_source
from config import settings


# ──────────────────────────────────────────────
# OPT-02: 取消订单
# ──────────────────────────────────────────────

class TestCancelBooking:
    def test_cancel_unpaid_order(self, db_session, persisted_user, persisted_booking):
        """未支付订单取消：置为 cancelled，不触发退款。"""
        orch = BookingOrchestrator(db_session)
        result = orch.handle_cancel("test_user_001", persisted_booking)

        assert result.success is True
        assert result.action == "cancel"
        assert persisted_booking.order_status == "cancelled"
        assert persisted_booking.payment_status == "unpaid"

    def test_cancel_paid_order_refunds(
        self, db_session, persisted_user, sample_wallet, persisted_booking
    ):
        """已支付订单取消：退款回钱包并置为 refunded。"""
        persisted_booking.payment_status = "paid"
        persisted_booking.order_status = "confirmed"
        db_session.flush()
        before = sample_wallet.balance

        orch = BookingOrchestrator(db_session)
        result = orch.handle_cancel("test_user_001", persisted_booking)

        assert result.success is True
        assert persisted_booking.order_status == "cancelled"
        assert persisted_booking.payment_status == "refunded"
        # 退回订单金额（58000 分）
        assert sample_wallet.balance == before + 58000
        assert "已退款" in result.message

    def test_cancel_already_cancelled(self, db_session, persisted_user, persisted_booking):
        """重复取消应被拒绝。"""
        persisted_booking.order_status = "cancelled"
        db_session.flush()

        orch = BookingOrchestrator(db_session)
        result = orch.handle_cancel("test_user_001", persisted_booking)

        assert result.success is False
        assert result.error_code == "already_cancelled"

    def test_cancel_wrong_user(self, db_session, persisted_user, persisted_booking):
        """非订单所有者不能取消。"""
        orch = BookingOrchestrator(db_session)
        result = orch.handle_cancel("someone_else", persisted_booking)

        assert result.success is False
        assert result.error_code == "forbidden"
        assert persisted_booking.order_status != "cancelled"


# ──────────────────────────────────────────────
# OPT-03: 搜索结果跨轮次选择
# ──────────────────────────────────────────────

@pytest.fixture
def svc(db_session):
    """WechatService 实例（intent_service 用 mock 占位，避免真实 Claude 调用）。"""
    return WechatService(db_session, cc2wechat=MagicMock(), intent_service=MagicMock())


class TestSelectionParsing:
    @pytest.mark.parametrize("text,expected", [
        ("订第1个", 0),
        ("第一个", 0),
        ("第2个", 1),
        ("我要第三个", 2),
        ("订第10个", 9),
        ("1", 0),
        ("3", 2),
        ("二", 1),
        ("帮我订", None),
        ("你好", None),
        ("", None),
    ])
    def test_parse_selection_index(self, svc, text, expected):
        assert svc._parse_selection_index(text) == expected

    def test_identifiers_flight(self, svc):
        out = svc._identifiers_from_item("flight", {"flightNo": "CA1234", "price": 880})
        assert out["flight_no"] == "CA1234"
        assert out["price"] == 880

    def test_identifiers_hotel(self, svc):
        out = svc._identifiers_from_item("hotel", {"hotelId": "H99", "price": 560})
        assert out["hotel_id"] == "H99"

    def test_identifiers_ticket(self, svc):
        out = svc._identifiers_from_item(
            "ticket", {"productId": 42, "resId": "R1", "productName": "故宫"}
        )
        assert out["product_id"] == 42
        assert out["resource_id"] == "R1"
        assert out["scenic_name"] == "故宫"


class TestApplySearchSelection:
    def _seed_cache(self, svc, session_id):
        session = svc.conversation_manager.get_or_create_session(session_id, "u1")
        session.entities["_search_cache"] = {
            "service_type": "flight",
            "items": [
                {"flightNo": "CA1", "price": 800},
                {"flightNo": "MU2", "price": 900},
            ],
            "search_params": {
                "departure_city": "深圳",
                "arrival_city": "北京",
                "departure_date": "2026-07-01",
            },
        }
        return session

    def test_selection_rewrites_to_booking(self, svc):
        sid = "sel-1"
        self._seed_cache(svc, sid)

        intent, entities, applied, err = svc._apply_search_selection(
            sid, "unknown", {}, "订第2个"
        )

        assert applied is True
        assert err is None
        assert intent == "flight_booking"
        assert entities["flight_no"] == "MU2"
        # 搜索参数被带入
        assert entities["departure_city"] == "深圳"
        assert entities["departure_date"] == "2026-07-01"

    def test_booking_intent_defaults_to_first(self, svc):
        sid = "sel-2"
        self._seed_cache(svc, sid)

        intent, entities, applied, err = svc._apply_search_selection(
            sid, "flight_booking", {}, "帮我订"
        )

        assert applied is True
        assert entities["flight_no"] == "CA1"  # 默认第 1 个

    def test_index_out_of_range(self, svc):
        sid = "sel-3"
        self._seed_cache(svc, sid)

        intent, entities, applied, err = svc._apply_search_selection(
            sid, "flight_booking", {}, "订第9个"
        )

        assert applied is False
        assert err is not None
        assert "序号超出范围" in err

    def test_no_cache_no_selection(self, svc):
        sid = "sel-4"
        # 不预置缓存
        svc.conversation_manager.get_or_create_session(sid, "u1")

        intent, entities, applied, err = svc._apply_search_selection(
            sid, "unknown", {}, "1"
        )

        assert applied is False
        assert intent == "unknown"


# ────────────────────────��─────────────────────
# OPT-04: 入站鉴权
# ──────────────────────────────────────────────

class TestWechatInboundAuth:
    def test_disabled_when_token_unset(self, monkeypatch):
        monkeypatch.setattr(settings, "WECHAT_INBOUND_TOKEN", "")
        # 不抛异常即放行
        assert verify_wechat_source(None) is None
        assert verify_wechat_source("anything") is None

    def test_valid_token_passes(self, monkeypatch):
        monkeypatch.setattr(settings, "WECHAT_INBOUND_TOKEN", "secret")
        assert verify_wechat_source("secret") is None

    def test_invalid_token_rejected(self, monkeypatch):
        monkeypatch.setattr(settings, "WECHAT_INBOUND_TOKEN", "secret")
        with pytest.raises(HTTPException) as exc:
            verify_wechat_source("wrong")
        assert exc.value.status_code == 401

    def test_missing_token_rejected(self, monkeypatch):
        monkeypatch.setattr(settings, "WECHAT_INBOUND_TOKEN", "secret")
        with pytest.raises(HTTPException) as exc:
            verify_wechat_source(None)
        assert exc.value.status_code == 401


# ──────────────────────────────────────────────
# OPT-08: 乘客信息录入（service 层）
# ──────────────────────────────────────────────

class TestTravelerProfileService:
    def test_set_and_get_roundtrip(self, db_session, persisted_user):
        svc = AccountService(db_session)
        travelers = [{
            "name": "张三", "mobile": "13800001111",
            "cert_type": "身份证", "cert_no": "440300199001011234",
        }]
        svc.set_traveler_profile("test_user_001", travelers)
        assert svc.get_traveler_profile("test_user_001") == travelers

    def test_get_none_when_unset(self, db_session, persisted_user):
        svc = AccountService(db_session)
        assert svc.get_traveler_profile("test_user_001") is None

    def test_set_empty_raises(self, db_session, persisted_user):
        svc = AccountService(db_session)
        with pytest.raises(ValueError):
            svc.set_traveler_profile("test_user_001", [])

    def test_orchestrator_loads_traveler(self, db_session, persisted_user):
        AccountService(db_session).set_traveler_profile(
            "test_user_001", [{"name": "张三", "mobile": "13800001111"}]
        )
        orch = BookingOrchestrator(db_session)
        tourists, contact = orch._load_traveler("test_user_001")
        assert tourists
        assert contact["mobile"] == "13800001111"


# ──────────────────────────────────────────────
# OPT-10: 订单取消路由（API 层）
# ──────────────────────────────────────────────

class TestOrderCancelRoute:
    @pytest.fixture
    def client(self, db_session):
        def _override_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_db
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c
        app.dependency_overrides.clear()

    def test_cancel_paid_order_refunds(
        self, client, db_session, persisted_user, sample_wallet, persisted_booking
    ):
        persisted_booking.payment_status = "paid"
        persisted_booking.order_status = "confirmed"
        db_session.flush()

        resp = client.post(
            f"/api/v1/orders/{persisted_booking.id}/cancel?user_id=test_user_001"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["order_status"] == "cancelled"
        assert body["refunded"] is True

    def test_cancel_not_found_404(self, client):
        resp = client.post("/api/v1/orders/999999/cancel?user_id=test_user_001")
        assert resp.status_code == 404

    def test_cancel_already_cancelled_409(
        self, client, db_session, persisted_user, persisted_booking
    ):
        persisted_booking.order_status = "cancelled"
        db_session.flush()

        resp = client.post(
            f"/api/v1/orders/{persisted_booking.id}/cancel?user_id=test_user_001"
        )
        assert resp.status_code == 409


# ──────────────────────────────────────────────
# OPT-12: 意图识别结构化输出（tool_use）
# ──────────────────────────────────────────────

class _Block:
    def __init__(self, type, input=None):
        self.type = type
        self.input = input or {}


class _Msg:
    def __init__(self, content):
        self.content = content


class TestIntentStructuredOutput:
    def test_call_claude_extracts_tool_use(self):
        svc = IntentService(api_key="x")
        svc.client = MagicMock()
        svc.client.messages.create.return_value = _Msg([
            _Block("tool_use", {
                "intent": "flight_search",
                "entities": {"departure_city": "深圳"},
                "confidence": 0.95,
            })
        ])
        data = svc._call_claude("prompt")
        assert data["intent"] == "flight_search"
        # 确认确实启用了 tool_use 强制结构化
        kwargs = svc.client.messages.create.call_args.kwargs
        assert kwargs["tool_choice"]["name"] == "report_intent"
        assert kwargs["tools"][0]["name"] == "report_intent"

    def test_call_claude_no_tool_use_returns_none(self):
        svc = IntentService(api_key="x")
        svc.client = MagicMock()
        svc.client.messages.create.return_value = _Msg([_Block("text")])
        assert svc._call_claude("prompt") is None

    def test_finalize_low_confidence_to_unknown(self):
        svc = IntentService(api_key="x")
        r = svc._finalize(
            {"intent": "flight_search", "entities": {}, "confidence": 0.5}, "查机票"
        )
        assert r.intent == "unknown"
        assert r.clarification_needed is True

    def test_finalize_valid_intent(self):
        svc = IntentService(api_key="x")
        r = svc._finalize(
            {"intent": "flight_search",
             "entities": {"departure_city": "深圳"},
             "confidence": 0.9},
            "查深圳的机票",
        )
        assert r.intent == "flight_search"
        assert r.confidence == 0.9

    def test_finalize_unknown_intent_downgraded(self):
        svc = IntentService(api_key="x")
        r = svc._finalize(
            {"intent": "not_a_real_intent", "entities": {}, "confidence": 0.99}, "x"
        )
        assert r.intent == "unknown"


# ──────────────────────────────────────────────
# OPT-11: 日志查看 API
# ──────────────────────────────────────────────

class TestLogsApi:
    def test_parse_lines_structured_and_continuation(self):
        from api.v1.logs import _parse_lines

        lines = [
            "2026-06-30 12:00:00 | INFO | mod:func:10 | 启动成功\n",
            "2026-06-30 12:00:01 | ERROR | mod:boom:20 | 出错了\n",
            "Traceback (most recent call last):\n",   # 续行拼到上一条
            '  File "x.py", line 1\n',
        ]
        entries = _parse_lines(lines)
        assert len(entries) == 2
        assert entries[0]["level"] == "INFO"
        assert entries[0]["source"] == "mod:func:10"
        assert "Traceback" in entries[1]["message"]

    def test_get_logs_filters_by_level(self, tmp_path, monkeypatch):
        from api.v1 import logs as logs_mod
        from config import settings

        log_path = tmp_path / "app.log"
        log_path.write_text(
            "2026-06-30 12:00:00 | INFO | a:b:1 | hello\n"
            "2026-06-30 12:00:01 | ERROR | a:b:2 | boom keyword\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(settings, "LOG_FILE", str(log_path))

        resp = logs_mod.get_logs(level="ERROR", keyword=None, limit=200, _admin={})
        assert resp.exists is True
        assert resp.total == 1
        assert resp.items[0].level == "ERROR"

        resp2 = logs_mod.get_logs(level=None, keyword="keyword", limit=200, _admin={})
        assert resp2.total == 1

    def test_get_logs_missing_file(self, tmp_path, monkeypatch):
        from api.v1 import logs as logs_mod
        from config import settings

        monkeypatch.setattr(settings, "LOG_FILE", str(tmp_path / "nope.log"))
        resp = logs_mod.get_logs(level=None, keyword=None, limit=200, _admin={})
        assert resp.exists is False
        assert resp.total == 0


# ─────────────────────────────���────────────────
# D2: 预订后报销（钉钉）
# ──────────────────────────────────────────────

class TestReimbursement:
    def test_dingtalk_offline_when_unconfigured(self):
        from integrations.dingtalk import DingTalkClient

        c = DingTalkClient(app_key="", app_secret="", process_code="")
        assert c.enabled is False
        r = c.submit_reimbursement("u1", [{"name": "金额", "value": "1"}])
        assert r["submitted"] is False
        assert r["reason"] == "not_configured"

    def test_dingtalk_enabled_flag(self):
        from integrations.dingtalk import DingTalkClient

        c = DingTalkClient(app_key="k", app_secret="s", process_code="PROC")
        assert c.enabled is True

    def test_submit_for_booking_creates_local_record(self, db_session, persisted_user):
        import json
        from database.models.booking_record import BookingRecord
        from services.reimbursement_service import ReimbursementService

        b = BookingRecord(
            user_id="test_user_001", booking_type="flight", order_id="TN777",
            order_status="confirmed", payment_status="paid", total_price=58000,
            booking_detail=json.dumps(
                {"params": {"arrival_city": "北京",
                            "departure_date": "2026-07-01",
                            "return_date": "2026-07-03"}},
                ensure_ascii=False,
            ),
        )
        db_session.add(b)
        db_session.flush()

        rec = ReimbursementService(db_session).submit_for_booking(
            "test_user_001", b, applicant_name="张三"
        )
        assert rec is not None
        assert rec.destination == "北京"
        assert rec.estimated_cost == 58000
        assert rec.applicant_name == "张三"
        assert rec.approval_status == "pending"
        assert str(b.id) in (rec.related_bookings or "")

    def test_paid_booking_triggers_reimbursement(
        self, db_session, persisted_user, sample_wallet
    ):
        import json
        from database.models.booking_record import BookingRecord
        from database.models.approval_record import ApprovalRecord
        from services.booking_orchestrator import BookingOrchestrator

        b = BookingRecord(
            user_id="test_user_001", booking_type="flight", order_id="TN888",
            order_status="pending", payment_status="unpaid", total_price=58000,
            booking_detail=json.dumps(
                {"params": {"arrival_city": "上海", "departure_date": "2026-08-01"}},
                ensure_ascii=False,
            ),
        )
        db_session.add(b)
        db_session.flush()

        result = BookingOrchestrator(db_session).handle_payment("test_user_001", b)
        assert result.success is True

        # 支付成功后应自动生成一条本地报销记录
        approvals = (
            db_session.query(ApprovalRecord)
            .filter_by(user_id="test_user_001")
            .all()
        )
        assert len(approvals) == 1
        assert approvals[0].destination == "上海"
        assert str(b.id) in (approvals[0].related_bookings or "")
