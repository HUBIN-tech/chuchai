"""预订前审批编排服务

串起「确认下单 → 发起钉钉审批 → 轮询/查询审批状态 → 通过后扣费出票」的核心逻辑。

与既有模块的关系：
- 查询审批状态：services/dingtalk_approval_gateway.DingTalkApprovalGateway（query_user_approve）
- 发起审批：ApprovalInitiator（此网关无法发起，故用 OAPI 直连；未配置则降级 Noop）
- 本地审批记录：services/approval_service.ApprovalService（approval_records 表）
- 扣费：services/payment_service.PaymentService（预存钱包）
- 消息回推：integrations/cc2wechat

设计要点：**任何一步失败都不炸主流程**；扣费**只在审批判定为通过后**发生。
"""
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from config import settings
from database.models.approval_record import ApprovalRecord
from database.models.booking_record import BookingRecord
from integrations.cc2wechat import CC2WechatClient, CC2WechatError, get_cc2wechat_client
from integrations.dingtalk import DingTalkClient
from integrations.dingtalk_mcp import DingTalkMCPError
from services.account_service import AccountService
from services.approval_service import ApprovalService
from services.dingtalk_approval_gateway import (
    APPROVED,
    PENDING,
    REJECTED,
    DingTalkApprovalGateway,
)
from services.payment_service import PaymentService

logger = logging.getLogger(__name__)

_TYPE_LABEL = {
    "flight": "机票", "hotel": "酒店", "train": "火车票",
    "ticket": "门票", "cruise": "邮轮", "holiday": "度假",
}


# ==================== 发起审批（可插拔） ====================

class ApprovalInitiator:
    """发起审批的抽象接口。"""

    @property
    def enabled(self) -> bool:  # pragma: no cover - 接口
        return False

    def initiate(
        self,
        dingtalk_user_id: Optional[str],
        booking_record: BookingRecord,
        reason: str,
    ) -> Dict[str, Any]:  # pragma: no cover - 接口
        raise NotImplementedError


class NoopInitiator(ApprovalInitiator):
    """未配置任何创建审批能力时的降级实现：不发起，仅本地挂待审批。"""

    @property
    def enabled(self) -> bool:
        return False

    def initiate(self, dingtalk_user_id, booking_record, reason) -> Dict[str, Any]:
        logger.info("未配置发起审批能力，跳过钉钉发起（仅本地待审批）")
        return {"submitted": False, "instance_id": None, "reason": "initiator_not_configured"}


class OAPIInitiator(ApprovalInitiator):
    """用钉钉 OAPI 直连（workflow/processInstances）发起审批。需要 app_key/secret/process_code。"""

    def __init__(self, client: Optional[DingTalkClient] = None):
        self.client = client or DingTalkClient()

    @property
    def enabled(self) -> bool:
        return self.client.enabled

    def initiate(self, dingtalk_user_id, booking_record, reason) -> Dict[str, Any]:
        if not dingtalk_user_id:
            return {"submitted": False, "instance_id": None, "reason": "no_dingtalk_user_id"}
        amount_yuan = (booking_record.total_price or 0) / 100
        form_values = [
            {"name": "事由", "value": reason},
            {"name": "金额", "value": f"{amount_yuan:.2f}"},
            {"name": "订单号", "value": str(booking_record.order_id or booking_record.id)},
        ]
        return self.client.create_process_instance(
            form_values=form_values,
            originator_userid=dingtalk_user_id,
        )


def build_default_initiator() -> ApprovalInitiator:
    """按配置选择发起器：OAPI 凭据齐全用 OAPI，否则降级 Noop。"""
    oapi = OAPIInitiator()
    return oapi if oapi.enabled else NoopInitiator()


# ==================== 核心编排 ====================

class PrebookApprovalService:
    """预订前审批编排。"""

    def __init__(
        self,
        db: Session,
        gateway: Optional[DingTalkApprovalGateway] = None,
        initiator: Optional[ApprovalInitiator] = None,
        cc2wechat: Optional[CC2WechatClient] = None,
    ):
        self.db = db
        self.gateway = gateway or DingTalkApprovalGateway()
        self.initiator = initiator or build_default_initiator()
        self.approval_service = ApprovalService(db)
        self.payment_service = PaymentService(db)
        self.account_service = AccountService(db)
        self.cc2wechat = cc2wechat or get_cc2wechat_client()

    # ---------- 1) 确认下单 → 挂待审批 + 发起 ----------

    def start_approval(
        self,
        user_id: str,
        booking_record: BookingRecord,
        applicant_name: Optional[str] = None,
    ) -> ApprovalRecord:
        """把订单挂为待审批，落一条本地审批记录，并尽力发起钉钉审批。"""
        params = self._parse_params(booking_record)
        destination, start_date, end_date = self._trip_dates(params)
        btype = booking_record.booking_type
        order_label = booking_record.order_id or booking_record.id
        reason = f"{_TYPE_LABEL.get(btype, btype)}订单 {order_label} 出行审批"

        # 订单挂待审批（不扣费）
        booking_record.order_status = "pending_approval"
        booking_record.updated_at = datetime.now()
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception(f"标记订单待审批失败: booking={booking_record.id}")

        # 本地审批记录
        record = self.approval_service.create_application(
            user_id=user_id,
            applicant_name=applicant_name or user_id,
            destination=str(destination),
            start_date=str(start_date),
            end_date=str(end_date),
            reason=reason,
            trip_type="business",
            estimated_cost=booking_record.total_price,
            related_bookings=[booking_record.id],
        )

        # 尽力发起钉钉审批
        try:
            dingtalk_uid = self._safe_dingtalk_uid(user_id)
            result = self.initiator.initiate(dingtalk_uid, booking_record, reason)
            if result.get("submitted") and result.get("instance_id"):
                self._set_instance_id(record, result["instance_id"])
        except Exception:
            logger.exception(f"发起钉钉审批异常(不影响流程): booking={booking_record.id}")

        return record

    # ---------- 2) 同步审批状态 ----------

    def sync_pending_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        """同步某用户所有 pending 审批，返回每条的处理结果摘要。"""
        pendings = (
            self.db.query(ApprovalRecord)
            .filter_by(user_id=user_id, approval_status="pending")
            .all()
        )
        return [self._sync_one(r) for r in pendings]

    def sync_all_pending(self) -> List[Dict[str, Any]]:
        """同步全部 pending 审批（供后台轮询）。"""
        pendings = (
            self.db.query(ApprovalRecord)
            .filter_by(approval_status="pending")
            .all()
        )
        results = []
        for r in pendings:
            try:
                results.append(self._sync_one(r))
            except Exception:
                logger.exception(f"同步审批异常: approval={r.id}")
        return results

    def _sync_one(self, record: ApprovalRecord) -> Dict[str, Any]:
        """查询并处理单条审批记录，返回 {approval_id, status}。"""
        if not self.gateway.enabled:
            return {"approval_id": record.id, "status": PENDING, "reason": "gateway_disabled"}

        dingtalk_uid = self._safe_dingtalk_uid(record.user_id)
        if not dingtalk_uid:
            return {"approval_id": record.id, "status": PENDING, "reason": "no_dingtalk_user_id"}

        try:
            structured = self.gateway.query_user_approvals(
                dingtalk_uid, biz_types=self._biz_types()
            )
        except DingTalkMCPError as e:
            logger.warning(f"查询钉钉审批失败: approval={record.id} err={e}")
            return {"approval_id": record.id, "status": PENDING, "reason": f"query_error: {e}"}

        status = self.gateway.evaluate(structured, instance_id=record.external_instance_id)

        if status == APPROVED:
            self._on_approved(record)
        elif status == REJECTED:
            self._on_rejected(record)
        return {"approval_id": record.id, "status": status}

    # ---------- 3) 通过 → 扣费出票 ----------

    def _on_approved(self, record: ApprovalRecord) -> None:
        record.approval_status = "approved"
        record.approver = record.approver or "钉钉审批"
        record.approval_comment = "钉钉审批通过，自动扣款出票"
        record.approved_at = datetime.now()
        record.updated_at = datetime.now()
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception(f"回写审批通过失败: approval={record.id}")

        for booking in self._related_bookings(record):
            self._pay_and_notify(record.user_id, booking)

    def _pay_and_notify(self, user_id: str, booking: BookingRecord) -> None:
        if booking.payment_status == "paid":
            return
        try:
            pay = self.payment_service.process_booking_payment(
                user_id=user_id, booking_record=booking, auto_pay=True
            )
        except Exception:
            logger.exception(f"审批通过后扣费异常: booking={booking.id}")
            return

        if pay.get("paid"):
            self._notify(user_id, self._paid_message(booking, pay.get("balance", 0)))
        else:
            # 余额不足等：订单保持 pending_approval，提示充值
            self._notify(user_id, self._insufficient_message(booking, pay))

    # ---------- 4) 驳回 → 取消 ----------

    def _on_rejected(self, record: ApprovalRecord) -> None:
        record.approval_status = "rejected"
        record.approval_comment = "钉钉审批驳回"
        record.approved_at = datetime.now()
        record.updated_at = datetime.now()
        for booking in self._related_bookings(record):
            if booking.order_status != "cancelled":
                booking.order_status = "cancelled"
                booking.updated_at = datetime.now()
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception(f"回写审批驳回失败: approval={record.id}")
            return
        self._notify(
            record.user_id,
            f"很抱歉，您的出行审批未通过，订单已取消。如有疑问请联系管理员。",
        )

    # ==================== 私有辅助 ====================

    def _related_bookings(self, record: ApprovalRecord) -> List[BookingRecord]:
        if not record.related_bookings:
            return []
        try:
            ids = json.loads(record.related_bookings)
        except (json.JSONDecodeError, TypeError):
            return []
        if not ids:
            return []
        return self.db.query(BookingRecord).filter(BookingRecord.id.in_(ids)).all()

    def _safe_dingtalk_uid(self, user_id: str) -> Optional[str]:
        try:
            return self.account_service.get_dingtalk_user_id(user_id)
        except Exception:
            return None

    def _set_instance_id(self, record: ApprovalRecord, instance_id: str) -> None:
        try:
            record.external_instance_id = str(instance_id)
            record.updated_at = datetime.now()
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.warning(f"回写审批实例号失败: approval={record.id}")

    def _notify(self, user_id: str, text: str) -> None:
        try:
            self.cc2wechat.send_text(user_id, text)
        except CC2WechatError as e:
            logger.warning(f"审批通知发送失败(仅日志): user={user_id} err={e}")
        except Exception:
            logger.exception(f"审批通知异常: user={user_id}")

    @staticmethod
    def _biz_types() -> Optional[List[int]]:
        raw = (settings.DINGTALK_APPROVAL_BIZTYPES or "").strip()
        if not raw:
            return None
        out = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return out or None

    def _paid_message(self, booking: BookingRecord, balance_cents: int) -> str:
        params = self._parse_params(booking)
        destination, start_date, end_date = self._trip_dates(params)
        type_label = _TYPE_LABEL.get(booking.booking_type, booking.booking_type)
        amount = (booking.total_price or 0) / 100
        return (
            f"审批已通过，已自动为您完成支付并出票。\n"
            f"类型：{type_label}\n"
            f"订单号：{booking.order_id or booking.id}\n"
            f"行程：{destination}  {start_date} ~ {end_date}\n"
            f"支付金额：¥{amount:.2f} 元\n"
            f"剩余余额：¥{balance_cents / 100:.2f} 元"
        )

    def _insufficient_message(self, booking: BookingRecord, pay: Dict[str, Any]) -> str:
        amount = (booking.total_price or 0) / 100
        balance = pay.get("balance", 0) / 100
        return (
            f"审批已通过，但预存余额不足，暂未扣款出票。\n"
            f"订单号：{booking.order_id or booking.id}\n"
            f"订单金额：¥{amount:.2f} 元，当前余额：¥{balance:.2f} 元\n"
            f"请联系管理员充值后回复「审批状态」重试。"
        )

    @staticmethod
    def _trip_dates(params: Dict[str, Any]):
        destination = (
            params.get("arrival_city") or params.get("city")
            or params.get("destination") or "出差"
        )
        start_date = (
            params.get("departure_date") or params.get("checkin_date")
            or params.get("depart_date") or datetime.now().strftime("%Y-%m-%d")
        )
        end_date = params.get("return_date") or params.get("checkout_date") or start_date
        if str(end_date) < str(start_date):
            end_date = start_date
        return destination, start_date, end_date

    @staticmethod
    def _parse_params(booking_record: BookingRecord) -> Dict[str, Any]:
        detail = booking_record.booking_detail
        if not detail or not isinstance(detail, str):
            return {}
        try:
            data = json.loads(detail)
        except (json.JSONDecodeError, TypeError):
            return {}
        params = data.get("params") if isinstance(data, dict) else None
        return params if isinstance(params, dict) else {}
