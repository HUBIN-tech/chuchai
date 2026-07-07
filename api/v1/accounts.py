"""
账户管理 API 路由

提供账户的 CRUD REST API,需要管理员认证(Bearer Token)
"""
import logging
import json
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.deps import get_db, get_current_admin
from core.exceptions import (
    AccountNotFoundError,
    DuplicateAccountError,
    AccountDisabledError,
    InvalidCredentialError,
    EncryptionError,
)
from services.account_service import AccountService
from schemas.account import (
    AccountCreate,
    AccountUpdate,
    AccountResponse,
    AccountStatusResponse,
    AccountListResponse,
    GenericMessageResponse,
    TravelerProfileItem,
    TravelerProfileUpdate,
    TravelerProfileResponse,
)
from database.models.user_account import UserAccount

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


def _serialize(account: UserAccount) -> AccountResponse:
    """将ORM对象转换为响应模型,自动反序列化JSON字段"""
    claude_config = None
    if account.claude_config:
        try:
            claude_config = json.loads(account.claude_config)
        except json.JSONDecodeError:
            logger.warning(f"账户 {account.user_id} claude_config 解析失败")

    preferences = None
    if account.preferences:
        try:
            preferences = json.loads(account.preferences)
        except json.JSONDecodeError:
            logger.warning(f"账户 {account.user_id} preferences 解析失败")

    return AccountResponse(
        user_id=account.user_id,
        enterprise_id=account.meituan_enterprise_id,
        claude_config=claude_config,
        preferences=preferences,
        status=account.status,
        created_at=account.created_at,
        updated_at=account.updated_at,
        last_active_at=account.last_active_at,
    )


@router.post(
    "",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建账户",
)
def create_account(
    payload: AccountCreate,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountResponse:
    """创建新的微信用户账户"""
    service = AccountService(db)
    try:
        account = service.create_account(
            user_id=payload.user_id,
            enterprise_id=payload.enterprise_id,
            access_key=payload.access_key,
            secret_key=payload.secret_key,
            claude_config=payload.claude_config,
            preferences=payload.preferences,
            verify_key=payload.verify_key,
        )
        return _serialize(account)
    except DuplicateAccountError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except InvalidCredentialError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except EncryptionError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


@router.get(
    "",
    response_model=AccountListResponse,
    summary="账户分页列表",
)
def list_accounts(
    offset: int = 0,
    limit: int = 50,
    status_filter: Optional[int] = None,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountListResponse:
    """
    分页查询账户列表

    Args:
        offset: 偏移量
        limit: 每页数量(<=200)
        status_filter: 可选,按状态过滤(1=启用,0=禁用,-1=删除)
    """
    limit = min(limit, 200)
    query = db.query(UserAccount)
    if status_filter is not None:
        query = query.filter_by(status=status_filter)

    total = query.count()
    items = (
        query.order_by(UserAccount.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return AccountListResponse(
        total=total,
        items=[_serialize(a) for a in items],
        offset=offset,
        limit=limit,
    )


@router.get(
    "/{user_id}",
    response_model=AccountResponse,
    summary="获取账户信息",
)
def get_account(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountResponse:
    """根据 user_id 获取账户(不返回明文API Key)"""
    service = AccountService(db)
    try:
        account = service.get_account(user_id, check_status=False)
        return _serialize(account)
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.patch(
    "/{user_id}",
    response_model=AccountResponse,
    summary="更新账户信息",
)
def update_account(
    user_id: str,
    payload: AccountUpdate,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountResponse:
    """更新账户的美团凭据/配置/偏好"""
    service = AccountService(db)
    try:
        account = service.update_account(
            user_id=user_id,
            enterprise_id=payload.enterprise_id,
            access_key=payload.access_key,
            secret_key=payload.secret_key,
            claude_config=payload.claude_config,
            preferences=payload.preferences,
            verify_key=payload.verify_key,
        )
        return _serialize(account)
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except InvalidCredentialError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except EncryptionError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )


@router.post(
    "/{user_id}/disable",
    response_model=AccountStatusResponse,
    summary="禁用账户",
)
def disable_account(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountStatusResponse:
    """禁用账户(status=0)"""
    service = AccountService(db)
    try:
        account = service.disable_account(user_id)
        return AccountStatusResponse(
            user_id=account.user_id,
            status=account.status,
            message="账户已禁用",
        )
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{user_id}/enable",
    response_model=AccountStatusResponse,
    summary="启用账户",
)
def enable_account(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> AccountStatusResponse:
    """启用账户(status=1)"""
    service = AccountService(db)
    try:
        account = service.enable_account(user_id)
        return AccountStatusResponse(
            user_id=account.user_id,
            status=account.status,
            message="账户已启用",
        )
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete(
    "/{user_id}",
    response_model=GenericMessageResponse,
    summary="删除账户",
)
def delete_account(
    user_id: str,
    soft_delete: bool = True,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> GenericMessageResponse:
    """
    删除账户

    Args:
        soft_delete: True=软删除(默认),False=物理删除
    """
    service = AccountService(db)
    try:
        service.delete_account(user_id, soft_delete=soft_delete)
        return GenericMessageResponse(success=True, message="账户已删除")
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


def _mask(value: Optional[str], keep_tail: int = 4) -> Optional[str]:
    """对手机号/证件号做脱敏，仅保留尾部若干位。"""
    if not value:
        return value
    if len(value) <= keep_tail:
        return "*" * len(value)
    return "*" * (len(value) - keep_tail) + value[-keep_tail:]


def _mask_travelers(travelers: Any) -> list:
    """把解密后的乘客信息脱敏为响应列表（兼容单人 dict / 多人 list）。"""
    if isinstance(travelers, dict):
        travelers = [travelers]
    if not isinstance(travelers, list):
        return []
    out = []
    for t in travelers:
        out.append(
            TravelerProfileItem(
                name=t.get("name", ""),
                mobile=_mask(t.get("mobile", ""), keep_tail=4) or "",
                cert_type=t.get("cert_type", "身份证"),
                cert_no=_mask(t.get("cert_no"), keep_tail=4),
            )
        )
    return out


@router.patch(
    "/{user_id}/traveler",
    response_model=TravelerProfileResponse,
    summary="设置默认乘客信息",
)
def set_traveler_profile(
    user_id: str,
    payload: TravelerProfileUpdate,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> TravelerProfileResponse:
    """加密存储用户默认乘客信息，供下单时自动填充 tourists/contact。"""
    service = AccountService(db)
    travelers = [t.model_dump() for t in payload.travelers]
    try:
        service.set_traveler_profile(user_id, travelers)
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except EncryptionError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e)
        )
    return TravelerProfileResponse(
        user_id=user_id,
        travelers=_mask_travelers(travelers),
        message="乘客信息已更新",
    )


@router.get(
    "/{user_id}/traveler",
    response_model=TravelerProfileResponse,
    summary="查看默认乘客信息（脱敏）",
)
def get_traveler_profile(
    user_id: str,
    db: Session = Depends(get_db),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> TravelerProfileResponse:
    """读取用户默认乘客信息，手机号/证件号脱敏返回。"""
    service = AccountService(db)
    try:
        service.get_account(user_id, check_status=False)
    except AccountNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    profile = service.get_traveler_profile(user_id)
    if not profile:
        return TravelerProfileResponse(
            user_id=user_id, travelers=[], message="尚未配置乘客信息"
        )
    return TravelerProfileResponse(
        user_id=user_id,
        travelers=_mask_travelers(profile),
        message="ok",
    )
