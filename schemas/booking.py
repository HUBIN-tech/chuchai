"""订单/预订记录相关的 Pydantic 数据模型"""
from typing import Optional, Dict, Any, List
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


class BookingResponse(BaseModel):
    """预订订单响应"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    booking_type: str
    order_id: Optional[str] = None
    order_status: str
    booking_detail: Optional[Dict[str, Any]] = None
    total_price: Optional[int] = None
    currency: Optional[str] = "CNY"
    payment_url: Optional[str] = None
    payment_status: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class BookingListResponse(BaseModel):
    """订单分页列表响应"""

    total: int
    items: List[BookingResponse]
    offset: int = 0
    limit: int = 50


class BookingStatusUpdate(BaseModel):
    """订单状态更新"""

    order_status: Optional[str] = Field(None, max_length=20)
    payment_status: Optional[str] = Field(None, max_length=20)
    order_id: Optional[str] = Field(None, max_length=100)
