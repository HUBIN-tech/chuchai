"""
账户管理服务测试
"""
import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime
from sqlalchemy.orm import Session

from services.account_service import AccountService
from database.models.user_account import UserAccount
from core.exceptions import (
    AccountNotFoundError,
    DuplicateAccountError,
    AccountDisabledError,
    InvalidCredentialError,
    EncryptionError
)


class TestAccountService:
    """账户服务测试类"""

    @pytest.fixture
    def mock_db(self):
        """模拟数据库会话"""
        return MagicMock(spec=Session)

    @pytest.fixture
    def account_service(self, mock_db):
        """创建账户服务实例"""
        return AccountService(db=mock_db)

    @pytest.fixture
    def sample_account(self):
        """示例账户数据"""
        return UserAccount(
            user_id="test_user_001",
            meituan_enterprise_id="mt_ent_123",
            meituan_access_key_encrypted="encrypted_ak_base64",
            meituan_secret_key_encrypted="encrypted_sk_base64",
            status=1,
            created_at=datetime.now(),
            updated_at=datetime.now(),
            last_active_at=datetime.now()
        )

    @patch('services.account_service.MeituanCLI')
    @patch('services.account_service.get_encryption_service')
    def test_create_account_success(self, mock_encryption, mock_meituan, account_service, mock_db):
        """测试创建账户成功"""
        # 模拟加密服务
        mock_enc_service = MagicMock()
        mock_enc_service.encrypt.side_effect = ["encrypted_ak", "encrypted_sk"]
        mock_encryption.return_value = mock_enc_service
        account_service.encryption_service = mock_enc_service

        # 模拟美团CLI验证成功
        mock_meituan_instance = MagicMock()
        mock_meituan_instance.verify_credentials.return_value = True
        mock_meituan.return_value = mock_meituan_instance

        # 模拟数据库查询返回None(账户不存在)
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        # 创建账户
        result = account_service.create_account(
            user_id="test_user_001",
            enterprise_id="mt_ent_123",
            access_key="plain_access_key",
            secret_key="plain_secret_key",
            preferences={"cabin_class": "economy"}
        )

        # 验证：accessKey/secretKey 均被加密
        mock_meituan.assert_called_once_with("mt_ent_123", "plain_access_key", "plain_secret_key")
        mock_enc_service.encrypt.assert_any_call("plain_access_key")
        mock_enc_service.encrypt.assert_any_call("plain_secret_key")
        assert mock_enc_service.encrypt.call_count == 2
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    @patch('services.account_service.get_encryption_service')
    def test_create_account_duplicate(self, mock_encryption, account_service, mock_db, sample_account):
        """测试创建重复账户"""
        # 模拟账户已存在
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        with pytest.raises(DuplicateAccountError) as exc_info:
            account_service.create_account(
                user_id="test_user_001",
                enterprise_id="mt_ent_123",
                access_key="access_key",
                secret_key="secret_key",
                verify_key=False
            )

        assert "已存在" in str(exc_info.value)

    @patch('services.account_service.MeituanCLI')
    def test_create_account_invalid_credentials(self, mock_meituan, account_service, mock_db):
        """测试创建账户时美团凭据无效"""
        # 模拟账户不存在
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        # 模拟美团CLI验证失败
        mock_meituan_instance = MagicMock()
        mock_meituan_instance.verify_credentials.return_value = False
        mock_meituan.return_value = mock_meituan_instance

        with pytest.raises(InvalidCredentialError):
            account_service.create_account(
                user_id="test_user_001",
                enterprise_id="mt_ent_123",
                access_key="invalid_ak",
                secret_key="invalid_sk",
                verify_key=True
            )

    @patch('services.account_service.get_encryption_service')
    def test_create_account_without_credentials_uses_global(self, mock_encryption, account_service, mock_db):
        """不提供美团凭据时创建成功：不加密、不验证，凭据列留空（运行时回退全局默认）"""
        mock_enc_service = MagicMock()
        mock_encryption.return_value = mock_enc_service
        account_service.encryption_service = mock_enc_service
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        account_service.create_account(user_id="u_global")

        mock_enc_service.encrypt.assert_not_called()
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    def test_get_decrypted_credentials_falls_back_to_global(self, account_service, mock_db, monkeypatch):
        """用户未配置自有凭据时，get_decrypted_credentials 回退到 .env 全局凭据"""
        from config import settings
        monkeypatch.setattr(settings, "MEITUAN_ENTERPRISE_ID", "GLOBAL_ENT")
        monkeypatch.setattr(settings, "MEITUAN_ACCESS_KEY", "GLOBAL_AK")
        monkeypatch.setattr(settings, "MEITUAN_SECRET_KEY", "GLOBAL_SK")

        acct = UserAccount(
            user_id="u_noc",
            meituan_enterprise_id=None,
            meituan_access_key_encrypted=None,
            meituan_secret_key_encrypted=None,
            status=1,
        )
        mock_db.query.return_value.filter_by.return_value.first.return_value = acct

        ent, ak, sk = account_service.get_decrypted_credentials("u_noc")

        assert (ent, ak, sk) == ("GLOBAL_ENT", "GLOBAL_AK", "GLOBAL_SK")

    def test_get_account_success(self, account_service, mock_db, sample_account):
        """测试获取账户成功"""
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.get_account("test_user_001")

        assert result.user_id == "test_user_001"
        assert result.status == 1

    def test_get_account_not_found(self, account_service, mock_db):
        """测试获取不存在的账户"""
        mock_db.query.return_value.filter_by.return_value.first.return_value = None

        with pytest.raises(AccountNotFoundError) as exc_info:
            account_service.get_account("non_existent_user")

        assert "不存在" in str(exc_info.value)

    def test_get_account_disabled(self, account_service, mock_db, sample_account):
        """测试获取已禁用的账户"""
        sample_account.status = 0
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        with pytest.raises(AccountDisabledError) as exc_info:
            account_service.get_account("test_user_001", check_status=True)

        assert "禁用" in str(exc_info.value)

    @patch('services.account_service.get_encryption_service')
    def test_get_decrypted_credentials(self, mock_encryption, account_service, mock_db, sample_account):
        """测试获取解密后的美团凭据（企业ID/accessKey/secretKey）"""
        # 模拟加密服务
        mock_enc_service = MagicMock()
        mock_enc_service.decrypt.side_effect = ["plain_access_key", "plain_secret_key"]
        mock_encryption.return_value = mock_enc_service
        account_service.encryption_service = mock_enc_service

        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        enterprise_id, access_key, secret_key = account_service.get_decrypted_credentials("test_user_001")

        assert enterprise_id == "mt_ent_123"
        assert access_key == "plain_access_key"
        assert secret_key == "plain_secret_key"
        assert mock_enc_service.decrypt.call_count == 2

    @patch('services.account_service.MeituanCLI')
    @patch('services.account_service.get_encryption_service')
    def test_update_account_credentials(self, mock_encryption, mock_meituan, account_service, mock_db, sample_account):
        """测试更新账户美团凭据"""
        # 模拟加密服务
        mock_enc_service = MagicMock()
        mock_enc_service.encrypt.side_effect = ["new_encrypted_ak", "new_encrypted_sk"]
        mock_encryption.return_value = mock_enc_service
        account_service.encryption_service = mock_enc_service

        # 模拟美团CLI验证成功
        mock_meituan_instance = MagicMock()
        mock_meituan_instance.verify_credentials.return_value = True
        mock_meituan.return_value = mock_meituan_instance

        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.update_account(
            user_id="test_user_001",
            access_key="new_access_key",
            secret_key="new_secret_key"
        )

        mock_enc_service.encrypt.assert_any_call("new_access_key")
        mock_enc_service.encrypt.assert_any_call("new_secret_key")
        mock_db.commit.assert_called_once()

    def test_disable_account(self, account_service, mock_db, sample_account):
        """测试禁用账户"""
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.disable_account("test_user_001")

        assert sample_account.status == 0
        mock_db.commit.assert_called_once()

    def test_enable_account(self, account_service, mock_db, sample_account):
        """测试启用账户"""
        sample_account.status = 0
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.enable_account("test_user_001")

        assert sample_account.status == 1
        mock_db.commit.assert_called_once()

    def test_delete_account_soft(self, account_service, mock_db, sample_account):
        """测试软删除账户"""
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        account_service.delete_account("test_user_001", soft_delete=True)

        assert sample_account.status == -1
        mock_db.commit.assert_called_once()
        mock_db.delete.assert_not_called()

    def test_delete_account_hard(self, account_service, mock_db, sample_account):
        """测试物理删除账户"""
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        account_service.delete_account("test_user_001", soft_delete=False)

        mock_db.delete.assert_called_once_with(sample_account)
        mock_db.commit.assert_called_once()

    @patch('services.account_service.get_encryption_service')
    @patch('services.account_service.MeituanCLI')
    def test_get_meituan_client(self, mock_meituan, mock_encryption, account_service, mock_db, sample_account):
        """测试获取美团客户端实例"""
        # 模拟加密服务
        mock_enc_service = MagicMock()
        mock_enc_service.decrypt.side_effect = ["plain_access_key", "plain_secret_key"]
        mock_encryption.return_value = mock_enc_service
        account_service.encryption_service = mock_enc_service

        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.get_meituan_client("test_user_001")

        mock_meituan.assert_called_once_with("mt_ent_123", "plain_access_key", "plain_secret_key")

    def test_get_user_preferences(self, account_service, mock_db, sample_account):
        """测试获取用户偏好"""
        sample_account.preferences = '{"cabin_class": "business", "hotel_star": "4"}'
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.get_user_preferences("test_user_001")

        assert result["cabin_class"] == "business"
        assert result["hotel_star"] == "4"

    def test_get_user_preferences_none(self, account_service, mock_db, sample_account):
        """测试获取空偏好"""
        sample_account.preferences = None
        mock_db.query.return_value.filter_by.return_value.first.return_value = sample_account

        result = account_service.get_user_preferences("test_user_001")

        assert result is None
