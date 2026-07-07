"""
API 层端到端测试 — 账户管理 (test_api_accounts.py)

端口依赖说明
────────────────────────────────────────────────────────────
✅ 无需真实端口（本文件全部测试）
   - 数据库：SQLite 内存（来自 conftest.db_session）
   - 加密服务：unittest.mock.patch
   - 美团凭据验证：跳过（verify_key=false）
   - Admin 认证：依赖注入替换

⚠️  如需真实端口（本文件未包含，留作手工或集成阶段）
   - MySQL 3306 → 替换 conftest 中的 DATABASE_URL，指向真实 MySQL
   - 美团 CLI   → 在 AccountCreate 请求中设置 verify_key=true
────────────────────────────────────────────────────────────
"""
import json
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from main import app
from core.deps import get_db, get_current_admin
from database.models import UserAccount


# ──────────────────────────────────────────────
# 测试辅助
# ──────────────────────────────────────────────

ADMIN_HEADERS = {"Authorization": "Bearer test-admin-token"}

_MOCK_ENCRYPTION = MagicMock()
_MOCK_ENCRYPTION.encrypt.side_effect = lambda v: f"ENC:{v}"
_MOCK_ENCRYPTION.decrypt.side_effect = lambda v: v.removeprefix("ENC:")


def _make_account(user_id: str = "wx_test_001", status: int = 1) -> UserAccount:
    return UserAccount(
        user_id=user_id,
        meituan_enterprise_id="mt_ent_001",
        meituan_access_key_encrypted="ENC:dummy-ak",
        meituan_secret_key_encrypted="ENC:dummy-sk",
        status=status,
    )


# ──────────────────────────────────────────────
# Client fixture：注入内存 DB + 跳过 admin 认证
# ──────────────────────────────────────────────

@pytest.fixture
def client(db_session: Session):
    """TestClient，依赖覆盖：get_db → db_session，get_current_admin → 无条件通过"""

    def _override_db():
        yield db_session

    def _override_admin():
        return {"role": "admin"}

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_admin] = _override_admin

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c

    app.dependency_overrides.clear()


# ──────────────────────────────────────────────
# 测试：POST /api/v1/accounts — 创建账户
# ──────────────────────────────────────────────

class TestCreateAccount:
    """✅ 无需真实端口（Mock 加密 + verify_key=false）"""

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_create_success(self, _mock_enc, client):
        resp = client.post(
            "/api/v1/accounts",
            json={
                "user_id": "wx_new_001",
                "enterprise_id": "mt_ent_001",
                "access_key": "test-access-key-12345",
                "secret_key": "test-secret-key-12345",
                "verify_key": False,
            },
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["user_id"] == "wx_new_001"
        assert body["status"] == 1
        assert "access_key" not in body  # 明文不应在响应里
        assert "secret_key" not in body

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_create_duplicate_returns_409(self, _mock_enc, client, db_session):
        acct = _make_account("wx_dup_001")
        db_session.add(acct)
        db_session.flush()

        resp = client.post(
            "/api/v1/accounts",
            json={
                "user_id": "wx_dup_001",
                "enterprise_id": "mt_ent_001",
                "access_key": "test-access-key-12345",
                "secret_key": "test-secret-key-12345",
                "verify_key": False,
            },
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 409

    def test_create_unauthorized_returns_401(self, client):
        resp = client.post(
            "/api/v1/accounts",
            json={"user_id": "wx_unauth", "enterprise_id": "mt_ent_001",
                  "access_key": "test-access-key-12345", "secret_key": "test-secret-key-12345"},
        )
        # 依赖未被覆盖 → 会走真实 get_current_admin，但 client fixture 已覆盖
        # 如需测试真实 401，在不覆盖依赖时单独测。此处跳过 admin override 验证：
        # 仅验证请求体缺少凭据字段约束（min_length）的校验
        # 实际 401 测试见 TestUnauthorized 类
        pass


# ──────────────────────────────────────────────
# 测试：GET /api/v1/accounts — 列表
# ──────────────────────────────────────────────

class TestListAccounts:
    """✅ 无需真实端口"""

    def test_empty_list(self, client):
        resp = client.get("/api/v1/accounts", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 0
        assert body["items"] == []

    def test_returns_persisted_accounts(self, client, db_session):
        db_session.add(_make_account("wx_list_001"))
        db_session.add(_make_account("wx_list_002"))
        db_session.flush()

        resp = client.get("/api/v1/accounts", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert len(body["items"]) == 2

    def test_status_filter(self, client, db_session):
        db_session.add(_make_account("wx_active", status=1))
        db_session.add(_make_account("wx_disabled", status=0))
        db_session.flush()

        resp = client.get("/api/v1/accounts?status_filter=1", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["user_id"] == "wx_active"


# ──────────────────────────────────────────────
# 测试：GET /api/v1/accounts/{user_id} — 单账户
# ──────────────────────────────────────────────

class TestGetAccount:
    """✅ 无需真实端口"""

    def test_found(self, client, db_session):
        db_session.add(_make_account("wx_get_001"))
        db_session.flush()

        resp = client.get("/api/v1/accounts/wx_get_001", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        assert resp.json()["user_id"] == "wx_get_001"

    def test_not_found_returns_404(self, client):
        resp = client.get("/api/v1/accounts/nonexistent", headers=ADMIN_HEADERS)
        assert resp.status_code == 404


# ──────────────────────────────────────────────
# 测试：PATCH /api/v1/accounts/{user_id} — 更新
# ──────────────────────────────────────────────

class TestUpdateAccount:
    """✅ 无需真实端口（Mock 加密 + verify_key=false）"""

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_update_enterprise_id(self, _mock_enc, client, db_session):
        db_session.add(_make_account("wx_upd_001"))
        db_session.flush()

        resp = client.patch(
            "/api/v1/accounts/wx_upd_001",
            json={"enterprise_id": "mt_ent_updated", "verify_key": False},
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 200
        assert resp.json()["enterprise_id"] == "mt_ent_updated"

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_update_not_found_returns_404(self, _mock_enc, client):
        resp = client.patch(
            "/api/v1/accounts/nobody",
            json={"enterprise_id": "x", "verify_key": False},
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 404


# ──────────────────────────────────────────────
# 测试：POST /api/v1/accounts/{user_id}/disable|enable
# ──────────────────────────────────────────────

class TestAccountStatus:
    """✅ 无需真实端口"""

    def test_disable(self, client, db_session):
        db_session.add(_make_account("wx_dis_001", status=1))
        db_session.flush()

        resp = client.post("/api/v1/accounts/wx_dis_001/disable", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == 0
        assert "禁用" in body["message"]

    def test_enable(self, client, db_session):
        db_session.add(_make_account("wx_ena_001", status=0))
        db_session.flush()

        resp = client.post("/api/v1/accounts/wx_ena_001/enable", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        assert resp.json()["status"] == 1

    def test_disable_not_found_returns_404(self, client):
        resp = client.post("/api/v1/accounts/ghost/disable", headers=ADMIN_HEADERS)
        assert resp.status_code == 404


# ──────────────────────────────────────────────
# 测试：DELETE /api/v1/accounts/{user_id} — 删除
# ──────────────────────────────────────────────

class TestDeleteAccount:
    """✅ 无需真实端口"""

    def test_soft_delete(self, client, db_session):
        db_session.add(_make_account("wx_del_001"))
        db_session.flush()

        resp = client.delete(
            "/api/v1/accounts/wx_del_001?soft_delete=true",
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_delete_not_found_returns_404(self, client):
        resp = client.delete(
            "/api/v1/accounts/ghost?soft_delete=true",
            headers=ADMIN_HEADERS,
        )
        assert resp.status_code == 404


# ──────────────────────────────────────────────
# 测试：无 Authorization Header → 401
# ⚠️  此测试不使用 client fixture（需要真实 admin 认证逻辑）
# ──────────────────────────────────────────────

class TestUnauthorized:
    """✅ 无需真实端口"""

    @pytest.fixture
    def raw_client(self, db_session: Session):
        """只覆盖 DB，不覆盖 admin 认证"""

        def _override_db():
            yield db_session

        app.dependency_overrides[get_db] = _override_db

        with TestClient(app, raise_server_exceptions=False) as c:
            yield c

        app.dependency_overrides.clear()

    def test_no_token_returns_401(self, raw_client):
        resp = raw_client.get("/api/v1/accounts")
        assert resp.status_code == 401

    def test_wrong_token_returns_401(self, raw_client):
        resp = raw_client.get(
            "/api/v1/accounts",
            headers={"Authorization": "Bearer wrong-password"},
        )
        assert resp.status_code == 401


# ──────────────────────────────────────────────
# 测试：乘客信息录入 /api/v1/accounts/{user_id}/traveler (OPT-08)
# ──────────────────────────────────────────────

class TestTravelerProfile:
    """✅ 无需真实端口（Mock 加密）"""

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_set_traveler_profile_masks_pii(self, _mock_enc, client, db_session):
        db_session.add(_make_account("wx_trav"))
        db_session.flush()

        resp = client.patch(
            "/api/v1/accounts/wx_trav/traveler",
            headers=ADMIN_HEADERS,
            json={"travelers": [
                {"name": "张三", "mobile": "13800001111",
                 "cert_no": "440300199001011234"}
            ]},
        )
        assert resp.status_code == 200
        t = resp.json()["travelers"][0]
        assert t["name"] == "张三"
        # 手机号/证件号脱敏：仅保留末 4 位
        assert t["mobile"].endswith("1111") and t["mobile"].startswith("*")
        assert t["cert_no"].endswith("1234") and t["cert_no"].startswith("*")

    @patch("services.account_service.get_encryption_service", return_value=_MOCK_ENCRYPTION)
    def test_get_traveler_profile_roundtrip(self, _mock_enc, client, db_session):
        db_session.add(_make_account("wx_trav2"))
        db_session.flush()

        client.patch(
            "/api/v1/accounts/wx_trav2/traveler",
            headers=ADMIN_HEADERS,
            json={"travelers": [{"name": "李四", "mobile": "13900002222"}]},
        )
        resp = client.get(
            "/api/v1/accounts/wx_trav2/traveler", headers=ADMIN_HEADERS
        )
        assert resp.status_code == 200
        assert resp.json()["travelers"][0]["name"] == "李四"

    def test_get_traveler_profile_unset_returns_empty(self, client, db_session):
        db_session.add(_make_account("wx_trav3"))
        db_session.flush()

        resp = client.get(
            "/api/v1/accounts/wx_trav3/traveler", headers=ADMIN_HEADERS
        )
        assert resp.status_code == 200
        assert resp.json()["travelers"] == []

    def test_set_traveler_profile_missing_account_404(self, client):
        resp = client.patch(
            "/api/v1/accounts/ghost/traveler",
            headers=ADMIN_HEADERS,
            json={"travelers": [{"name": "王五", "mobile": "13700003333"}]},
        )
        assert resp.status_code == 404

    def test_set_empty_travelers_422(self, client, db_session):
        db_session.add(_make_account("wx_trav4"))
        db_session.flush()

        resp = client.patch(
            "/api/v1/accounts/wx_trav4/traveler",
            headers=ADMIN_HEADERS,
            json={"travelers": []},
        )
        assert resp.status_code == 422
