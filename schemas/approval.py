"""审批申报相关的 Pydantic 数据模型"""
from typing import Optional, List
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


class ApprovalCreate(BaseModel):
    """提交出差申请"""

    user_id: str = Field(..., min_length=1, max_length=50, description="申请人微信用户ID")
    applicant_name: str = Field(..., min_length=1, max_length=50, description="申请人姓名")
    destination: str = Field(..., min_length=1, max_length=100, description="目的地")
    start_date: str = Field(..., description="开始日期 YYYY-MM-DD")
    end_date: str = Field(..., description="结束日期 YYYY-MM-DD")
    reason: str = Field(..., min_length=1, description="出差事由")
    trip_type: str = Field("business", description="出差类型 business/training/visit/other")
    estimated_cost: Optional[int] = Field(None, ge=0, description="预估费用(分)")
    approver: Optional[str] = Field(None, max_length=50, description="审批人")
    related_bookings: Optional[List[int]] = Field(None, description="关联订单ID列表")


class ApprovalDecision(BaseModel):
    """审批决策(通过/驳回)"""

    approver: str = Field(..., min_length=1, max_length=50, description="审批人")
    comment: Optional[str] = Field(None, description="审批意见")


class ApprovalCancel(BaseModel):
    """申请人撤销请求"""

    user_id: str = Field(..., min_length=1, max_length=50, description="申请人ID")


class ApprovalResponse(BaseModel):
    """审批记录响应"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    applicant_name: str
    trip_type: str
    destination: str
    start_date: str
    end_date: str
    estimated_cost: Optional[int] = None
    reason: str
    approver: Optional[str] = None
    approval_status: str
    approval_comment: Optional[str] = None
    approved_at: Optional[datetime] = None
    related_bookings: Optional[List[int]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ApprovalListResponse(BaseModel):
    """审批列表响应"""

    total: int
    items: List[ApprovalResponse]
    offset: int = 0
    limit: int = 50


class AttachBookingRequest(BaseModel):
    """关联订单到审批"""

    booking_id: int = Field(..., gt=0)
