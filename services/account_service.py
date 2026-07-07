"""
账户管理服务

提供用户账户的CRUD操作,包括美团凭据(accessKey/secretKey)的加密/解密处理
"""
import logging
import json
from typing import Optional, Dict, Any
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from database.models.user_account import UserAccount
from core.security import get_encryption_service
from config import settings
from core.exceptions import (
    AccountNotFoundError,
    DuplicateAccountError,
    AccountDisabledError,
    EncryptionError,
    InvalidCredentialError
)
from integrations.meituan_cli import MeituanCLI

logger = logging.getLogger(__name__)


class AccountService:
    """账户管理服务类"""

    def __init__(self, db: Session):
        """
        初始化账户服务

        Args:
            db: 数据库会话
        """
        self.db = db
        self.encryption_service = get_encryption_service()

    def create_account(
        self,
        user_id: str,
        enterprise_id: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        claude_config: Optional[Dict[str, Any]] = None,
        preferences: Optional[Dict[str, Any]] = None,
        verify_key: bool = True
    ) -> UserAccount:
        """
        创建用户账户

        美团凭据（enterprise_id/access_key/secret_key）为可选：
        全部留空时该用户使用 .env 全局默认凭据；提供时按用户覆盖全局。

        Args:
            user_id: 微信用户标识
            enterprise_id: 美团企业ID（明文，可选）
            access_key: 美团accessKey（明文，可选）
            secret_key: 美团secretKey（明文，可选）
            claude_config: Claude配置字典
            preferences: 用户偏好字典
            verify_key: 是否验证凭据有效性（仅当同时提供 access_key/secret_key 时生效）

        Returns:
            创建的用户账户对象

        Raises:
            DuplicateAccountError: 账户已存在
            InvalidCredentialError: 凭据无效
            EncryptionError: 加密失败
        """
        try:
            # 检查账户是否已存在
            existing = self.db.query(UserAccount).filter_by(user_id=user_id).first()
            if existing:
                logger.warning(f"账户已存在: {user_id}")
                raise DuplicateAccountError(f"用户 {user_id} 已存在")

            has_own_credentials = bool(access_key and secret_key)

            # 仅当用户提供了自己的 accessKey/secretKey 时才验证与加密
            encrypted_access_key = None
            encrypted_secret_key = None
            if has_own_credentials:
                if verify_key:
                    logger.info(f"验证美团凭据: {user_id}")
                    meituan_client = MeituanCLI(
                        enterprise_id or settings.MEITUAN_ENTERPRISE_ID, access_key, secret_key
                    )
                    if not meituan_client.verify_credentials():
                        logger.error(f"无效的美团凭据: {user_id}")
                        raise InvalidCredentialError("美团凭据验证失败,请检查企业ID/accessKey/secretKey是否正确")

                try:
                    encrypted_access_key = self.encryption_service.encrypt(access_key)
                    encrypted_secret_key = self.encryption_service.encrypt(secret_key)
                except Exception as e:
                    logger.error(f"加密失败: {str(e)}")
                    raise EncryptionError(f"美团凭据加密失败: {str(e)}")

            # 创建账户对象（凭据列留空 → 运行时回退到全局默认）
            account = UserAccount(
                user_id=user_id,
                meituan_enterprise_id=enterprise_id,
                meituan_access_key_encrypted=encrypted_access_key,
                meituan_secret_key_encrypted=encrypted_secret_key,
                claude_config=json.dumps(claude_config) if claude_config else None,
                preferences=json.dumps(preferences) if preferences else None,
                status=1,  # 启用状态
                last_active_at=datetime.now()
            )

            # 保存到数据库
            self.db.add(account)
            self.db.commit()
            self.db.refresh(account)

            logger.info(f"账户创建成功: {user_id}")
            return account

        except (DuplicateAccountError, InvalidCredentialError, EncryptionError):
            self.db.rollback()
            raise
        except IntegrityError as e:
            self.db.rollback()
            logger.error(f"数据库完整性错误: {str(e)}")
            raise DuplicateAccountError(f"账户创建失败: {str(e)}")
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建账户异常: {str(e)}")
            raise

    def get_account(self, user_id: str, check_status: bool = True) -> UserAccount:
        """
        获取用户账户

        Args:
            user_id: 微信用户标识
            check_status: 是否检查账户状态

        Returns:
            用户账户对象

        Raises:
            AccountNotFoundError: 账户不存在
            AccountDisabledError: 账户已禁用
        """
        account = self.db.query(UserAccount).filter_by(user_id=user_id).first()

        if not account:
            logger.warning(f"账户不存在: {user_id}")
            raise AccountNotFoundError(f"用户 {user_id} 不存在")

        if check_status:
            if account.status == 0:
                logger.warning(f"账户已禁用: {user_id}")
                raise AccountDisabledError(f"用户 {user_id} 已被禁用")
            elif account.status == -1:
                logger.warning(f"账户已删除: {user_id}")
                raise AccountNotFoundError(f"用户 {user_id} 已被删除")

        return account

    def get_decrypted_credentials(self, user_id: str) -> tuple[str, str, str]:
        """
        获取该用户实际生效的美团凭据（企业ID/accessKey/secretKey）。

        优先级：用户自有凭据（数据库，已解密） > 全局默认凭据（.env）。
        用户只要没有同时配置 accessKey 与 secretKey，就整体回退到全局默认。

        Args:
            user_id: 微信用户标识

        Returns:
            (enterprise_id, access_key, secret_key) 三元组（明文）

        Raises:
            AccountNotFoundError: 账户不存在
            AccountDisabledError: 账户已禁用
            EncryptionError: 解密失败
        """
        account = self.get_account(user_id, check_status=True)

        # 用户未配置自有 accessKey/secretKey → 使用全局默认
        if not (account.meituan_access_key_encrypted and account.meituan_secret_key_encrypted):
            return (
                settings.MEITUAN_ENTERPRISE_ID,
                settings.MEITUAN_ACCESS_KEY,
                settings.MEITUAN_SECRET_KEY,
            )

        try:
            access_key = self.encryption_service.decrypt(account.meituan_access_key_encrypted)
            secret_key = self.encryption_service.decrypt(account.meituan_secret_key_encrypted)
            enterprise_id = account.meituan_enterprise_id or settings.MEITUAN_ENTERPRISE_ID
            logger.debug(f"美团凭据解密成功: {user_id}")
            return enterprise_id, access_key, secret_key
        except Exception as e:
            logger.error(f"解密失败: {str(e)}")
            raise EncryptionError(f"美团凭据解密失败: {str(e)}")

    def update_account(
        self,
        user_id: str,
        enterprise_id: Optional[str] = None,
        access_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        claude_config: Optional[Dict[str, Any]] = None,
        preferences: Optional[Dict[str, Any]] = None,
        dingtalk_user_id: Optional[str] = None,
        verify_key: bool = True
    ) -> UserAccount:
        """
        更新用户账户

        Args:
            user_id: 微信用户标识
            enterprise_id: 新的美团企业ID(可选)
            access_key: 新的美团accessKey(明文,可选)
            secret_key: 新的美团secretKey(明文,可选)
            claude_config: 新的Claude配置(可选)
            preferences: 新的用户偏好(可选)
            verify_key: 是否验证新凭据

        Returns:
            更新后的账户对象

        Raises:
            AccountNotFoundError: 账户不存在
            InvalidCredentialError: 新凭据无效
            EncryptionError: 加密失败
        """
        try:
            account = self.get_account(user_id, check_status=False)

            # 更新美团凭据（企业ID/accessKey/secretKey，任一提供则视为更新凭据）
            if enterprise_id is not None or access_key is not None or secret_key is not None:
                new_enterprise_id = enterprise_id if enterprise_id is not None else account.meituan_enterprise_id

                if verify_key:
                    # 校验需要完整三元组：缺失部分用库中已存的解密值补齐
                    verify_access_key = (
                        access_key if access_key is not None
                        else self.encryption_service.decrypt(account.meituan_access_key_encrypted)
                    )
                    verify_secret_key = (
                        secret_key if secret_key is not None
                        else self.encryption_service.decrypt(account.meituan_secret_key_encrypted)
                    )
                    logger.info(f"验证新的美团凭据: {user_id}")
                    meituan_client = MeituanCLI(new_enterprise_id, verify_access_key, verify_secret_key)
                    if not meituan_client.verify_credentials():
                        raise InvalidCredentialError("新的美团凭据验证失败")

                try:
                    account.meituan_enterprise_id = new_enterprise_id
                    if access_key is not None:
                        account.meituan_access_key_encrypted = self.encryption_service.encrypt(access_key)
                    if secret_key is not None:
                        account.meituan_secret_key_encrypted = self.encryption_service.encrypt(secret_key)
                except Exception as e:
                    raise EncryptionError(f"新美团凭据加密失败: {str(e)}")

            # 更新其他字段
            if dingtalk_user_id is not None:
                account.dingtalk_user_id = dingtalk_user_id

            if claude_config is not None:
                account.claude_config = json.dumps(claude_config)

            if preferences is not None:
                account.preferences = json.dumps(preferences)

            # 更新时间戳
            account.updated_at = datetime.now()

            self.db.commit()
            self.db.refresh(account)

            logger.info(f"账户更新成功: {user_id}")
            return account

        except (AccountNotFoundError, InvalidCredentialError, EncryptionError):
            self.db.rollback()
            raise
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新账户异常: {str(e)}")
            raise

    def update_last_active(self, user_id: str) -> None:
        """
        更新用户最后活跃时间

        Args:
            user_id: 微信用户标识
        """
        try:
            account = self.get_account(user_id, check_status=False)
            account.last_active_at = datetime.now()
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新活跃时间失败: {str(e)}")

    def disable_account(self, user_id: str) -> UserAccount:
        """
        禁用账户

        Args:
            user_id: 微信用户标识

        Returns:
            更新后的账户对象

        Raises:
            AccountNotFoundError: 账户不存在
        """
        try:
            account = self.get_account(user_id, check_status=False)
            account.status = 0
            account.updated_at = datetime.now()
            self.db.commit()
            self.db.refresh(account)

            logger.info(f"账户已禁用: {user_id}")
            return account

        except Exception as e:
            self.db.rollback()
            logger.error(f"禁用账户异常: {str(e)}")
            raise

    def enable_account(self, user_id: str) -> UserAccount:
        """
        启用账户

        Args:
            user_id: 微信用户标识

        Returns:
            更新后的账户对象

        Raises:
            AccountNotFoundError: 账户不存在
        """
        try:
            account = self.get_account(user_id, check_status=False)
            account.status = 1
            account.updated_at = datetime.now()
            self.db.commit()
            self.db.refresh(account)

            logger.info(f"账户已启用: {user_id}")
            return account

        except Exception as e:
            self.db.rollback()
            logger.error(f"启用账户异常: {str(e)}")
            raise

    def delete_account(self, user_id: str, soft_delete: bool = True) -> None:
        """
        删除账户

        Args:
            user_id: 微信用户标识
            soft_delete: True=软删除(标记为-1),False=物理删除

        Raises:
            AccountNotFoundError: 账户不存在
        """
        try:
            account = self.get_account(user_id, check_status=False)

            if soft_delete:
                account.status = -1
                account.updated_at = datetime.now()
                self.db.commit()
                logger.info(f"账户已软删除: {user_id}")
            else:
                self.db.delete(account)
                self.db.commit()
                logger.info(f"账户已物理删除: {user_id}")

        except Exception as e:
            self.db.rollback()
            logger.error(f"删除账户异常: {str(e)}")
            raise

    def get_meituan_client(self, user_id: str) -> MeituanCLI:
        """
        获取用户的美团CLI客户端实例

        Args:
            user_id: 微信用户标识

        Returns:
            美团CLI客户端实例

        Raises:
            AccountNotFoundError: 账户不存在
            AccountDisabledError: 账户已禁用
            EncryptionError: 解密失败
        """
        enterprise_id, access_key, secret_key = self.get_decrypted_credentials(user_id)
        return MeituanCLI(enterprise_id, access_key, secret_key)

    def get_user_preferences(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        获取用户偏好设置

        Args:
            user_id: 微信用户标识

        Returns:
            用户偏好字典,如果未设置则返回None
        """
        account = self.get_account(user_id, check_status=True)
        if account.preferences:
            try:
                return json.loads(account.preferences)
            except json.JSONDecodeError:
                logger.error(f"用户偏好JSON解析失败: {user_id}")
                return None
        return None

    def get_claude_config(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        获取Claude配置

        Args:
            user_id: 微信用户标识

        Returns:
            Claude配置字典,如果未设置则返回None
        """
        account = self.get_account(user_id, check_status=True)
        if account.claude_config:
            try:
                return json.loads(account.claude_config)
            except json.JSONDecodeError:
                logger.error(f"Claude配置JSON解析失败: {user_id}")
                return None
        return None

    def set_traveler_profile(
        self, user_id: str, travelers: list
    ) -> UserAccount:
        """
        加密存储用户的默认乘客信息（下单时用于填充 tourists/contact）。

        Args:
            user_id: 微信用户标识
            travelers: 乘客 dict 列表，每人含 name/mobile/cert_type/cert_no；
                       第 1 位默认作为联系人。

        Returns:
            更新后的账户对象

        Raises:
            AccountNotFoundError: 账户不存在
            EncryptionError: 加密失败
        """
        if not travelers:
            raise ValueError("乘客信息不能为空")

        account = self.get_account(user_id, check_status=False)
        try:
            encrypted = self.encryption_service.encrypt(
                json.dumps(travelers, ensure_ascii=False)
            )
        except Exception as e:
            logger.error(f"乘客信息加密失败: user={user_id}, error={e}")
            raise EncryptionError(f"乘客信息加密失败: {str(e)}")

        try:
            account.traveler_profile_encrypted = encrypted
            account.updated_at = datetime.now()
            self.db.commit()
            self.db.refresh(account)
            logger.info(f"乘客信息已更新: user={user_id}, count={len(travelers)}")
            return account
        except Exception as e:
            self.db.rollback()
            logger.error(f"保存乘客信息失败: user={user_id}, error={e}")
            raise

    def get_traveler_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        获取并解密用户的默认乘客信息（用于下单时自动填充 tourists/contact）。

        Returns:
            dict 或 list，含 name/mobile/cert_type/cert_no 等字段，或 None（未配置时）
        """
        account = self.get_account(user_id, check_status=True)
        if not account.traveler_profile_encrypted:
            return None
        try:
            enc = get_encryption_service()
            raw = enc.decrypt(account.traveler_profile_encrypted)
            return json.loads(raw)
        except Exception as e:
            logger.error(f"解密乘客信息失败: user={user_id}, error={e}")
            return None

    def get_dingtalk_user_id(self, user_id: str) -> Optional[str]:
        """获取该微信用户对应的钉钉 userid（用于查询钉钉审批单）。未配置返回 None。"""
        account = self.get_account(user_id, check_status=False)
        return account.dingtalk_user_id or None

    def set_dingtalk_user_id(self, user_id: str, dingtalk_user_id: str) -> UserAccount:
        """设置该微信用户对应的钉钉 userid。"""
        account = self.get_account(user_id, check_status=False)
        account.dingtalk_user_id = dingtalk_user_id
        account.updated_at = datetime.now()
        try:
            self.db.commit()
            self.db.refresh(account)
            logger.info(f"钉钉userid已更新: user={user_id}")
            return account
        except Exception as e:
            self.db.rollback()
            logger.error(f"保存钉钉userid失败: user={user_id}, error={e}")
            raise
