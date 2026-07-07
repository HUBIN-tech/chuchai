"""账户管理相关的 Pydantic 数据模型"""
from typing import Optional, Dict, Any
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


class AccountCreate(BaseModel):
    """创建账户请求体

    美团凭据均为可选：留空则该用户使用 .env 中的全局默认凭据。
    """

    user_id: str = Field(..., min_length=1, max_length=50, description="微信用户标识")
    enterprise_id: Optional[str] = Field(None, max_length=64, description="美团企业ID（留空用全局默认）")
    access_key: Optional[str] = Field(None, min_length=8, description="美团accessKey(明文，留空用全局默认)")
    secret_key: Optional[str] = Field(None, min_length=8, description="美团secretKey(明文，留空用全局默认)")
    claude_config: Optional[Dict[str, Any]] = Field(None, description="Claude配置")
    preferences: Optional[Dict[str, Any]] = Field(None, description="用户偏好")
    verify_key: bool = Field(True, description="是否在创建时验证美团凭据有效性（仅当提供了凭据时生效）")


class AccountUpdate(BaseModel):
    """更新账户请求体"""

    enterprise_id: Optional[str] = Field(None, max_length=64, description="新的美团企业ID")
    access_key: Optional[str] = Field(None, min_length=8, description="新的美团accessKey")
    secret_key: Optional[str] = Field(None, min_length=8, description="新的美团secretKey")
    claude_config: Optional[Dict[str, Any]] = None
    preferences: Optional[Dict[str, Any]] = None
    verify_key: bool = Field(True, description="是否验证新美团凭据")


class AccountResponse(BaseModel):
    """账户信息响应（不返回明文 accessKey/secretKey）"""

    model_config = ConfigDict(from_attributes=True)

    user_id: str
    enterprise_id: Optional[str] = None
    claude_config: Optional[Dict[str, Any]] = None
    preferences: Optional[Dict[str, Any]] = None
    status: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    last_active_at: Optional[datetime] = None


class AccountStatusResponse(BaseModel):
    """账户状态变更响应"""

    user_id: str
    status: int
    message: str


class GenericMessageResponse(BaseModel):
    """通用消息响应"""

    success: bool = True
    message: str = "ok"


class AccountListResponse(BaseModel):
    """账户分页列表响应"""

    total: int
    items: list[AccountResponse]
    offset: int = 0
    limit: int = 50


class TravelerProfileItem(BaseModel):
    """单个乘客信息"""

    name: str = Field(..., min_length=1, max_length=50, description="乘客姓名")
    mobile: str = Field(..., min_length=6, max_length=20, description="手机号")
    cert_type: str = Field("身份证", max_length=20, description="证件类型")
    cert_no: Optional[str] = Field(None, max_length=40, description="证件号码")


class TravelerProfileUpdate(BaseModel):
    """设置默认乘客信息请求体（支持单人或多人）"""

    travelers: list[TravelerProfileItem] = Field(
        ..., min_length=1, description="乘客列表，至少 1 人；第 1 位默认作为联系人"
    )


class TravelerProfileResponse(BaseModel):
    """乘客信息响应（证件号/手机号脱敏）"""

    user_id: str
    travelers: list[TravelerProfileItem]
    message: str = "ok"
