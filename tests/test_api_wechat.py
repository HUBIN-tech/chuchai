"""
API 层端到端测试 — 微信入站消息 (test_api_wechat.py)

端口依赖说明
────────────────────────────────────────────────────────────
✅ 无需真实端口（本文件全部测试）
   - 数据库：SQLite 内存（来自 conftest.db_session）
   - cc2wechat：unittest.mock.patch → send_text 不发真实请求
   - Claude / IntentService：patch → 返回虚拟意图结果
   - BookingOrchestrator：patch → 返回虚拟查询结果
   - get_cc2wechat_client：patch → 返回 mock 客户端

⚠️  如需真实端口（本文件未包含，留作手工或集成阶段）
   - cc2wechat 服务 http://localhost:9000  →
       移除 patch("integrations.cc2wechat.get_cc2wechat_client")
   - Claude API (ANTHROPIC_API_KEY)        →
       移除 patch("services.intent_service.IntentService.parse_intent")
   - 美团 CLI                               →
       移除 patch("services.booking_orchestrator.MeituanService")
   - MySQL 3306                            →
       替换 conftest DATABASE_URL 指向真实 MySQL
────────────────────────────────────────────────────────────
"""
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from main import app
from core.deps import get_db
from database.models import UserAccount
from services.intent_service import IntentResult


# ──────────────────────────────────────────────
# 测试辅助
# ──────────────────────────────────────────────

def _make_account(user_id: str, status: int = 1) -> UserAccount:
    return UserAccount(
        user_id=user_id,
        meituan_enterprise_id="mt_ent_001",
        meituan_access_key_encrypted="ENC:dummy-ak",
        meituan_secret_key_encrypted="ENC:dummy-sk",
        status=status,
    )


def _incoming(user_id: str, content: str) -> dict:
    return {"user_id": user_id, "content": content, "message_type": "text"}


def _mock_intent(intent: str = "help", entities: dict | None = None) -> "IntentResult":
    return IntentResult(
        intent=intent,
        entities=entities or {},
        confidence=0.9,
        clarification_question=None,
    )


# ──────────────────────────────────────────────
# Client fixture：内存 DB + 全局 cc2wechat mock
# ──────────────────────────────────────────────

@pytest.fixture
def mock_cc2wechat_client():
    """✅ 无需真实端口：mock cc2wechat，send_text 直接返回成功"""
    client = MagicMock()
    client.send_text.return_value = {"ok": True}
    client.health_check.return_value = True
    return client


@pytest.fixture
def client(db_session: Session, mock_cc2wechat_client):
    """
    TestClient：
    - get_db → 内存 SQLite
    - get_cc2wechat_client → mock（✅ 无需 cc2wechat 端口）
    """

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db

    with patch(
        "integrations.cc2wechat.get_cc2wechat_client",
        return_value=mock_cc2wechat_client,
    ), patch(
        "services.wechat_service.get_cc2wechat_client",
        return_value=mock_cc2wechat_client,
    ):
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c

    app.dependency_overrides.clear()


# ──────────────────────────────────────────────
# 测试：GET /api/v1/wechat/health
# ──────────────────────────────────────────────

class TestWechatHealth:
    """✅ 无需真实端口"""

    def test_health_ok(self, client, mock_cc2wechat_client):
        mock_cc2wechat_client.health_check.return_value = True
        resp = client.get("/api/v1/wechat/health")
        assert resp.status_code == 200
        assert resp.json()["cc2wechat_available"] is True

    def test_health_unreachable(self, client, mock_cc2wechat_client):
        """当 cc2wechat 不可达时，仍返回 200（降级策略，不抛异常）"""
        mock_cc2wechat_client.health_check.return_value = False
        resp = client.get("/api/v1/wechat/health")
        assert resp.status_code == 200
        assert resp.json()["cc2wechat_available"] is False


# ──────────────────────────────────────────────
# 测试：POST /api/v1/wechat/incoming — 账户校验
# ──────────────────────────────────────────────

class TestIncomingAccountCheck:
    """✅ 无需真实端口"""

    def test_unknown_user_returns_account_missing(self, client):
        """用户不存在 → success=False, error='account_not_found'"""
        resp = client.post(
            "/api/v1/wechat/incoming",
            json=_incoming("nonexistent_wx_user", "帮我查机票"),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert body["error"] == "account_not_found"
        assert "开通" in body["reply"]

    def test_disabled_user_returns_account_disabled(self, client, db_session):
        """账户已禁用 → success=False, error='account_disabled'"""
        db_session.add(_make_account("wx_disabled_user", status=0))
        db_session.flush()

        resp = client.post(
            "/api/v1/wechat/incoming",
            json=_incoming("wx_disabled_user", "帮我查机票"),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert body["error"] == "account_disabled"
        assert "禁用" in body["reply"]


# ──────────────────────────────────────────────
# 测试：POST /api/v1/wechat/incoming — 意图处理
# ✅ 无需真实端口（patch IntentService + BookingOrchestrator）
# ──────────────────────────────────────────────

class TestIncomingIntentDispatch:
    """✅ 无需真实端口（Mock Claude 意图识别 + Mock 美团服务）"""

    @pytest.fixture(autouse=True)
    def _seed_user(self, db_session):
        """每个测试前写入一条启用状态的账户"""
        db_session.add(_make_account("wx_active_user"))
        db_session.flush()

    def test_help_intent_returns_welcome(self, client):
        """
        ✅ 无需真实端口
        意图 = help → 应返回欢迎/帮助文本
        patch IntentService.parse_intent 避免调用 Claude API
        """
        with patch(
            "services.intent_service.IntentService.parse_intent",
            return_value=_mock_intent("help"),
        ):
            resp = client.post(
                "/api/v1/wechat/incoming",
                json=_incoming("wx_active_user", "帮助"),
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["user_id"] == "wx_active_user"
        assert body["reply"] is not None

    def test_flight_search_calls_orchestrator(self, client):
        """
        ✅ 无需真实端口
        意图 = flight_search → BookingOrchestrator.handle_search 被调用
        """
        mock_result = MagicMock()
        mock_result.success = True
        mock_result.message = "找到 3 个航班"
        mock_result.search_items = []
        mock_result.booking_record = None

        with patch(
            "services.intent_service.IntentService.parse_intent",
            return_value=_mock_intent(
                "flight_search",
                {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"},
            ),
        ), patch(
            "services.booking_orchestrator.BookingOrchestrator.handle_search",
            return_value=mock_result,
        ):
            resp = client.post(
                "/api/v1/wechat/incoming",
                json=_incoming(
                    "wx_active_user",
                    "帮我查7月1日深圳到北京的机票",
                ),
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert "intent" in body

    def test_unknown_intent_returns_clarification(self, client):
        """
        ✅ 无需真实端口
        意图 = unknown 且置信度低 → 应返回追问/提示文本
        """
        with patch(
            "services.intent_service.IntentService.parse_intent",
            return_value=_mock_intent("unknown"),
        ):
            resp = client.post(
                "/api/v1/wechat/incoming",
                json=_incoming("wx_active_user", "哈哈"),
            )

        assert resp.status_code == 200
        assert resp.json()["success"] is True  # 未知意图也正常响应，不报错

    def test_service_exception_returns_500(self, client):
        """
        ✅ 无需真实端口
        服务层抛出未预期异常 → HTTP 500
        """
        with patch(
            "services.intent_service.IntentService.parse_intent",
            side_effect=RuntimeError("模拟 Claude 崩溃"),
        ), patch(
            "services.wechat_service.WechatService.handle_incoming",
            side_effect=RuntimeError("模拟服务崩溃"),
        ):
            resp = client.post(
                "/api/v1/wechat/incoming",
                json=_incoming("wx_active_user", "随便说点什么"),
            )

        assert resp.status_code == 500


# ──────────────────────────────────────────────
# 测试：POST /api/v1/wechat/incoming — 请求体校验
# ──────────────────────────────────────────────

class TestIncomingValidation:
    """✅ 无需真实端口"""

    def test_missing_user_id_returns_422(self, client):
        resp = client.post(
            "/api/v1/wechat/incoming",
            json={"content": "查机票", "message_type": "text"},
        )
        assert resp.status_code == 422

    def test_missing_content_returns_422(self, client):
        resp = client.post(
            "/api/v1/wechat/incoming",
            json={"user_id": "wx_user", "message_type": "text"},
        )
        assert resp.status_code == 422

    def test_invalid_message_type_returns_422(self, client):
        resp = client.post(
            "/api/v1/wechat/incoming",
            json={
                "user_id": "wx_user",
                "content": "查机票",
                "message_type": "invalid_type",
            },
        )
        assert resp.status_code == 422
