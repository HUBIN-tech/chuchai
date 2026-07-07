"""
审批申报业务服务

负责出差申请的创建、列表、审批、关联订单
"""
import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from database.models.approval_record import ApprovalRecord
from database.models.booking_record import BookingRecord

logger = logging.getLogger(__name__)


VALID_STATUSES = {"pending", "approved", "rejected", "cancelled"}
VALID_TRIP_TYPES = {"business", "training", "visit", "other"}


class ApprovalNotFoundError(Exception):
    """审批记录不存在"""

    pass


class InvalidApprovalStateError(Exception):
    """审批状态非法"""

    pass


class ApprovalService:
    """审批申报服务"""

    def __init__(self, db: Session):
        self.db = db

    # ==================== 创建/查询 ====================

    def create_application(
        self,
        user_id: str,
        applicant_name: str,
        destination: str,
        start_date: str,
        end_date: str,
        reason: str,
        trip_type: str = "business",
        estimated_cost: Optional[int] = None,
        approver: Optional[str] = None,
        related_bookings: Optional[List[int]] = None,
    ) -> ApprovalRecord:
        """提交出差申请"""
        if trip_type not in VALID_TRIP_TYPES:
            raise InvalidApprovalStateError(f"非法出差类型: {trip_type}")

        if start_date > end_date:
            raise InvalidApprovalStateError("开始日期不能晚于结束日期")

        record = ApprovalRecord(
            user_id=user_id,
            applicant_name=applicant_name,
            trip_type=trip_type,
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            estimated_cost=estimated_cost,
            reason=reason,
            approver=approver,
            approval_status="pending",
            related_bookings=json.dumps(related_bookings) if related_bookings else None,
        )

        try:
            self.db.add(record)
            self.db.commit()
            self.db.refresh(record)
            logger.info(f"审批申请已创建: id={record.id} user={user_id}")
            return record
        except Exception as e:
            self.db.rollback()
            logger.error(f"创建审批申请失败: {str(e)}")
            raise

    def get_application(self, record_id: int) -> ApprovalRecord:
        """获取审批申请详情"""
        record = self.db.query(ApprovalRecord).filter_by(id=record_id).first()
        if not record:
            raise ApprovalNotFoundError(f"审批记录不存在: id={record_id}")
        return record

    def list_applications(
        self,
        user_id: Optional[str] = None,
        approval_status: Optional[str] = None,
        approver: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        查询审批列表(支持多条件过滤)

        Returns:
            {"total": int, "items": [...]}
        """
        query = self.db.query(ApprovalRecord)

        if user_id:
            query = query.filter_by(user_id=user_id)
        if approval_status:
            if approval_status not in VALID_STATUSES:
                raise InvalidApprovalStateError(f"非法状态: {approval_status}")
            query = query.filter_by(approval_status=approval_status)
        if approver:
            query = query.filter_by(approver=approver)

        total = query.count()
        items = (
            query.order_by(ApprovalRecord.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return {"total": total, "items": items}

    # ==================== 审批操作 ====================

    def approve(
        self,
        record_id: int,
        approver: str,
        comment: Optional[str] = None,
    ) -> ApprovalRecord:
        """审批通过"""
        return self._update_status(
            record_id, "approved", approver=approver, comment=comment
        )

    def reject(
        self,
        record_id: int,
        approver: str,
        comment: Optional[str] = None,
    ) -> ApprovalRecord:
        """审批驳回"""
        return self._update_status(
            record_id, "rejected", approver=approver, comment=comment
        )

    def cancel(self, record_id: int, user_id: str) -> ApprovalRecord:
        """申请人撤销(只有 pending 状态可撤销,且必须本人)"""
        record = self.get_application(record_id)
        if record.user_id != user_id:
            raise InvalidApprovalStateError("仅申请人可撤销该申请")
        if record.approval_status != "pending":
            raise InvalidApprovalStateError(
                f"当前状态 {record.approval_status} 不可撤销"
            )

        record.approval_status = "cancelled"
        record.updated_at = datetime.now()

        try:
            self.db.commit()
            self.db.refresh(record)
            return record
        except Exception:
            self.db.rollback()
            raise

    def _update_status(
        self,
        record_id: int,
        new_status: str,
        approver: str,
        comment: Optional[str] = None,
    ) -> ApprovalRecord:
        record = self.get_application(record_id)
        if record.approval_status != "pending":
            raise InvalidApprovalStateError(
                f"当前状态 {record.approval_status} 不可再次审批"
            )

        record.approval_status = new_status
        record.approver = approver
        record.approval_comment = comment
        record.approved_at = datetime.now()
        record.updated_at = datetime.now()

        try:
            self.db.commit()
            self.db.refresh(record)
            logger.info(
                f"审批操作完成: id={record_id} -> {new_status} by {approver}"
            )
            return record
        except Exception:
            self.db.rollback()
            raise

    # ==================== 关联订单 ====================

    def attach_booking(self, record_id: int, booking_id: int) -> ApprovalRecord:
        """将订单关联到审批申请"""
        record = self.get_application(record_id)

        # 校验订单存在且属于同一用户
        booking = self.db.query(BookingRecord).filter_by(id=booking_id).first()
        if not booking:
            raise ValueError(f"订单不存在: id={booking_id}")
        if booking.user_id != record.user_id:
            raise InvalidApprovalStateError("订单与申请单用户不一致")

        related: List[int] = (
            json.loads(record.related_bookings) if record.related_bookings else []
        )
        if booking_id not in related:
            related.append(booking_id)

        record.related_bookings = json.dumps(related)
        record.updated_at = datetime.now()

        try:
            self.db.commit()
            self.db.refresh(record)
            return record
        except Exception:
            self.db.rollback()
            raise

    def get_related_bookings(self, record_id: int) -> List[BookingRecord]:
        """获取关联订单列表"""
        record = self.get_application(record_id)
        if not record.related_bookings:
            return []

        try:
            ids = json.loads(record.related_bookings)
        except json.JSONDecodeError:
            return []

        if not ids:
            return []

        return self.db.query(BookingRecord).filter(BookingRecord.id.in_(ids)).all()
