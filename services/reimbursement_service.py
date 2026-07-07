"""预订后报销服务（决策 D2）

在订单支付成功后，自动生成一笔报销审批：
1. 始终在本地 `approval_records` 落一条 pending 报销记录（Web 审批页可见）；
2. 若钉钉凭据已配置且 REIMBURSEMENT_ENABLED=true，再推送到钉钉审批，
   并把钉钉实例号回写到审批意见。

整个流程为**尽力而为**：任何失败都只记录日志，绝不影响下单/支付主流程。
"""
import json
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from config import settings
from database.models.booking_record import BookingRecord
from integrations.dingtalk import DingTalkClient
from services.approval_service import ApprovalService

logger = logging.getLogger(__name__)

_TYPE_LABEL = {
    "flight": "机票", "hotel": "酒店", "train": "火车票",
    "ticket": "门票", "cruise": "邮轮", "holiday": "度假",
}


class ReimbursementService:
    """预订后报销编排"""

    def __init__(self, db: Session, dingtalk: Optional[DingTalkClient] = None):
        self.db = db
        self.approval_service = ApprovalService(db)
        self.dingtalk = dingtalk or DingTalkClient()

    def submit_for_booking(
        self,
        user_id: str,
        booking_record: BookingRecord,
        applicant_name: Optional[str] = None,
    ) -> Optional[Any]:
        """为已支付订单生成报销审批。返回本地 ApprovalRecord，失败返回 None。"""
        params = self._parse_params(booking_record)
        btype = booking_record.booking_type
        type_label = _TYPE_LABEL.get(btype, btype)

        destination = (
            params.get("arrival_city")
            or params.get("city")
            or params.get("destination")
            or "出差"
        )
        start_date = (
            params.get("departure_date")
            or params.get("checkin_date")
            or params.get("depart_date")
            or datetime.now().strftime("%Y-%m-%d")
        )
        end_date = (
            params.get("return_date")
            or params.get("checkout_date")
            or start_date
        )
        if end_date < start_date:
            end_date = start_date

        order_label = booking_record.order_id or booking_record.id
        reason = f"{type_label}订单 {order_label} 预订后报销"

        # 1) 本地报销记录
        record = self.approval_service.create_application(
            user_id=user_id,
            applicant_name=applicant_name or user_id,
            destination=str(destination),
            start_date=str(start_date),
            end_date=str(end_date),
            reason=reason,
            trip_type="business",
            estimated_cost=booking_record.total_price,
            approver=settings.DINGTALK_DEFAULT_APPROVER or None,
            related_bookings=[booking_record.id],
        )

        # 2) 钉钉推送（可选）
        if settings.REIMBURSEMENT_ENABLED and self.dingtalk.enabled:
            amount_yuan = (booking_record.total_price or 0) / 100
            form_values = [
                {"name": "报销事由", "value": reason},
                {"name": "金额", "value": f"{amount_yuan:.2f}"},
                {"name": "目的地", "value": str(destination)},
                {"name": "出差日期", "value": f"{start_date} ~ {end_date}"},
            ]
            approvers = (
                [settings.DINGTALK_DEFAULT_APPROVER]
                if settings.DINGTALK_DEFAULT_APPROVER else None
            )
            result = self.dingtalk.submit_reimbursement(
                originator_userid=user_id,
                form_values=form_values,
                approvers=approvers,
            )
            if result.get("submitted"):
                self._tag_dingtalk_instance(record, result.get("instance_id"))

        return record

    def _tag_dingtalk_instance(self, record, instance_id: Optional[str]) -> None:
        """把钉钉审批实例号回写到本地记录（存于审批意见）。"""
        if not instance_id:
            return
        try:
            record.approval_comment = f"钉钉报销单: {instance_id}"
            record.updated_at = datetime.now()
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.warning("回写钉钉实例号失败")

    @staticmethod
    def _parse_params(booking_record: BookingRecord) -> Dict[str, Any]:
        """从 booking_detail JSON 取出原始下单参数。"""
        detail = booking_record.booking_detail
        if not detail or not isinstance(detail, str):
            return {}
        try:
            data = json.loads(detail)
        except (json.JSONDecodeError, TypeError):
            return {}
        params = data.get("params") if isinstance(data, dict) else None
        return params if isinstance(params, dict) else {}
