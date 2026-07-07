"""
预订流程编排器

统一处理查询 → 选择 → 确认 → 支付的完整预订链路。
将 wechat_service 中分散的预订/查询/支付逻辑集中到此类，
便于独立测试和复用。
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from config import settings
from core.exceptions import BusinessTripException, MeituanAPIError
from database.models.booking_record import BookingRecord
from services.account_service import AccountService
from services.payment_service import PaymentService
from services.meituan_service import MeituanService
from services.wallet_service import InsufficientBalanceError

logger = logging.getLogger(__name__)

# 意图 -> 美团 service_type 映射
_INTENT_TO_SERVICE: Dict[str, str] = {
    "flight_search":  "flight",
    "hotel_search":   "hotel",
    "train_search":   "train",
    "ticket_search":  "ticket",
    "cruise_search":  "cruise",
    "holiday_search": "holiday",
    "flight_booking":  "flight",
    "hotel_booking":   "hotel",
    "train_booking":   "train",
    "ticket_booking":  "ticket",
    "cruise_booking":  "cruise",
    "holiday_booking": "holiday",
}

# 各类型查询所需的必填字段
_REQUIRED_SEARCH_PARAMS: Dict[str, List[str]] = {
    "flight":  ["departure_city", "arrival_city", "departure_date"],
    "hotel":   ["arrival_city", "checkin_date", "checkout_date"],
    "train":   ["departure_city", "arrival_city", "departure_date"],
    "ticket":  ["arrival_city"],
    "cruise":  ["departure_city"],
    "holiday": ["arrival_city"],
}


@dataclass
class BookingResult:
    """编排结果，供上层（wechat_service）直接转为回复文本"""
    success: bool
    action: str                          # search | book | pay | error
    message: str                         # 给用户展示的文字
    booking_record: Optional[BookingRecord] = None
    search_items: List[Dict[str, Any]] = field(default_factory=list)
    balance_after: Optional[int] = None  # 支付后余额（分）
    error_code: Optional[str] = None


class BookingOrchestrator:
    """
    预订流程编排器

    职责：
    - 参数校验（缺字段时返回明确 error_code，让调用方追问）
    - 调用美团查询/下单
    - 触发钱包支付（可选）
    - 格式化结果列表（前5条）
    """

    def __init__(self, db: Session):
        self.db = db
        self.account_service = AccountService(db)
        self.meituan_service = MeituanService(db)
        self.payment_service = PaymentService(db)

    # ================================================================
    # 公共入口
    # ================================================================

    def handle_search(
        self,
        user_id: str,
        intent: str,
        entities: Dict[str, Any],
    ) -> BookingResult:
        """
        执行查询流程。

        Args:
            user_id:  微信用户标识
            intent:   *_search 类意图
            entities: 已归一化的实体字典

        Returns:
            BookingResult，action="search"
        """
        service_type = _INTENT_TO_SERVICE.get(intent)
        if not service_type:
            return BookingResult(
                success=False, action="error",
                message="不支持此查询类型。",
                error_code="unsupported_intent",
            )

        missing = self._check_params(service_type, entities)
        if missing:
            return BookingResult(
                success=False, action="error",
                message=self._missing_param_hint(missing),
                error_code="missing_params",
            )

        try:
            result = self.meituan_service.search(
                user_id=user_id,
                service_type=service_type,
                params=entities,
            )
        except MeituanAPIError as e:
            return BookingResult(
                success=False, action="error",
                message=f"查询失败：{e}",
                error_code="meituan_error",
            )
        except Exception as e:
            logger.exception(f"查询异常: user={user_id} intent={intent}")
            return BookingResult(
                success=False, action="error",
                message="查询服务暂时不可用，请稍后再试。",
                error_code="internal_error",
            )

        items = self._extract_items(result)
        msg = self._format_search_result(service_type, items)
        return BookingResult(
            success=True, action="search",
            message=msg,
            search_items=items,
        )

    def handle_booking(
        self,
        user_id: str,
        intent: str,
        entities: Dict[str, Any],
        auto_pay: bool = False,
    ) -> BookingResult:
        """
        执行预订流程（search → saveOrder → 落库 → 可选支付）。

        Args:
            user_id:   微信用户标识
            intent:    *_booking 类意图
            entities:  已归一化的实体字典
            auto_pay:  是否立即从钱包扣款

        Returns:
            BookingResult，action="book" 或 "pay"
        """
        service_type = _INTENT_TO_SERVICE.get(intent)
        if not service_type:
            return BookingResult(
                success=False, action="error",
                message="不支持此预订类型。",
                error_code="unsupported_intent",
            )

        missing = self._check_params(service_type, entities)
        if missing:
            return BookingResult(
                success=False, action="error",
                message=self._missing_param_hint(missing),
                error_code="missing_params",
            )

        # 获取乘客信息（从账户的 traveler_profile 解密）
        tourists, contact = self._load_traveler(user_id)
        if not tourists:
            return BookingResult(
                success=False, action="error",
                message="您的账户尚未配置乘客信息，请联系管理员完善 traveler_profile 后再预订。",
                error_code="no_traveler_profile",
            )

        try:
            booking_record = self.meituan_service.book(
                user_id=user_id,
                booking_type=service_type,
                params=entities,
                tourists=tourists,
                contact=contact,
            )
        except BusinessTripException as e:
            return BookingResult(
                success=False, action="error",
                message=f"预订失败：{e}",
                error_code="booking_failed",
            )
        except Exception as e:
            logger.exception(f"预订异常: user={user_id} intent={intent}")
            return BookingResult(
                success=False, action="error",
                message="预订服务暂时不可用，请稍后再试。",
                error_code="internal_error",
            )

        # 预订前审批模式：挂待审批并发起钉钉审批，不立即支付（优先于 auto_pay）
        if settings.PREBOOK_APPROVAL_ENABLED:
            return self._start_prebook_approval(user_id, booking_record, tourists)

        # 不需要自动支付，返回待支付状态
        if not auto_pay:
            price_yuan = (booking_record.total_price or 0) / 100
            return BookingResult(
                success=True, action="book",
                message=(
                    f"预订成功！\n"
                    f"订单号：{booking_record.order_id or booking_record.id}\n"
                    f"金额：¥{price_yuan:.2f} 元\n"
                    f"回复「支付订单 {booking_record.order_id or booking_record.id}」完成支付\n"
                    f"或回复「查询余额」查看钱包余额"
                ),
                booking_record=booking_record,
            )

        # 自动支付
        return self._do_payment(user_id, booking_record, action_label="book")

    def handle_payment(
        self,
        user_id: str,
        booking_record: BookingRecord,
    ) -> BookingResult:
        """
        对已存在的预订记录执行支付。

        Args:
            user_id:        微信用户标识
            booking_record: 待支付的预订记录

        Returns:
            BookingResult，action="pay"
        """
        if booking_record.payment_status == "paid":
            return BookingResult(
                success=False, action="pay",
                message=f"订单 {booking_record.order_id or booking_record.id} 已支付，无需重复操作。",
                error_code="already_paid",
                booking_record=booking_record,
            )
        return self._do_payment(user_id, booking_record, action_label="pay")

    def handle_cancel(
        self,
        user_id: str,
        booking_record: BookingRecord,
    ) -> BookingResult:
        """
        取消一笔预订记录。若已支付则退款回钱包，并将订单状态置为 cancelled。

        Args:
            user_id:        微信用户标识
            booking_record: 待取消的预订记录

        Returns:
            BookingResult，action="cancel"
        """
        if booking_record.user_id != user_id:
            return BookingResult(
                success=False, action="cancel",
                message="无权操作该订单。",
                error_code="forbidden",
            )

        if booking_record.order_status == "cancelled":
            return BookingResult(
                success=False, action="cancel",
                message=f"订单 {booking_record.order_id or booking_record.id} 已取消，无需重复操作。",
                error_code="already_cancelled",
                booking_record=booking_record,
            )

        refunded = 0
        # 已支付订单：先退款回钱包
        if booking_record.payment_status == "paid":
            amount = booking_record.total_price or 0
            if amount > 0:
                try:
                    self.payment_service.wallet_service.process_refund(
                        user_id=user_id,
                        amount=amount,
                        booking_id=booking_record.id,
                        order_id=booking_record.order_id,
                        description=f"取消{booking_record.booking_type}订单退款",
                    )
                    refunded = amount
                except Exception:
                    logger.exception(
                        f"取消订单退款失败: user={user_id} booking={booking_record.id}"
                    )
                    return BookingResult(
                        success=False, action="cancel",
                        message="退款处理失败，订单未取消，请稍后重试或联系管理员。",
                        error_code="refund_error",
                        booking_record=booking_record,
                    )
            booking_record.payment_status = "refunded"

        booking_record.order_status = "cancelled"
        booking_record.updated_at = datetime.now()

        try:
            self.db.commit()
            self.db.refresh(booking_record)
        except Exception:
            self.db.rollback()
            logger.exception(
                f"取消订单落库失败: user={user_id} booking={booking_record.id}"
            )
            return BookingResult(
                success=False, action="cancel",
                message="取消订单失败，请稍后重试。",
                error_code="internal_error",
                booking_record=booking_record,
            )

        order_label = booking_record.order_id or booking_record.id
        msg = f"订单 {order_label} 已取消。"
        if refunded:
            msg += f"\n已退款 ¥{refunded/100:.2f} 元至您的钱包。"
        return BookingResult(
            success=True, action="cancel",
            message=msg,
            booking_record=booking_record,
            balance_after=(
                self.payment_service.wallet_service.get_balance(user_id)
                if refunded else None
            ),
        )

    # ================================================================
    # 私有辅助
    # ================================================================

    def _start_prebook_approval(
        self,
        user_id: str,
        booking_record: BookingRecord,
        tourists: List[Dict[str, Any]],
    ) -> BookingResult:
        """预订前审批：挂待审批 + 发起钉钉审批，返回待审批提示（不扣费）。"""
        applicant_name = tourists[0].get("name") if tourists else None
        try:
            from services.prebook_approval_service import PrebookApprovalService
            PrebookApprovalService(self.db).start_approval(
                user_id, booking_record, applicant_name=applicant_name
            )
        except Exception:
            logger.exception(
                f"发起预订前审批失败(订单已挂待审批): user={user_id} booking={booking_record.id}"
            )
        price_yuan = (booking_record.total_price or 0) / 100
        return BookingResult(
            success=True, action="book",
            message=(
                f"预订成功，已提交审批。\n"
                f"订单号：{booking_record.order_id or booking_record.id}\n"
                f"金额：¥{price_yuan:.2f} 元\n"
                f"审批通过后将自动扣款并出票。可回复「审批状态」查询进度。"
            ),
            booking_record=booking_record,
        )

    def _do_payment(
        self,
        user_id: str,
        booking_record: BookingRecord,
        action_label: str,
    ) -> BookingResult:
        """执行钱包扣款并返回结果。"""
        try:
            pay_result = self.payment_service.process_booking_payment(
                user_id=user_id,
                booking_record=booking_record,
                auto_pay=True,
            )
        except Exception as e:
            logger.exception(f"支付异常: user={user_id} booking={booking_record.id}")
            return BookingResult(
                success=False, action="pay",
                message="支付处理失败，请稍后重试。",
                error_code="payment_error",
                booking_record=booking_record,
            )

        if pay_result.get("paid"):
            amount = (booking_record.total_price or 0) / 100
            balance = pay_result.get("balance", 0) / 100
            # 预订后报销（决策 D2）：支付成功后尽力而为地发起报销，绝不影响支付结果
            self._submit_reimbursement(user_id, booking_record)
            return BookingResult(
                success=True, action=action_label,
                message=(
                    f"支付成功！（预存账户扣款）\n"
                    f"订单号：{booking_record.order_id or booking_record.id}\n"
                    f"支付金额：¥{amount:.2f} 元\n"
                    f"剩余余额：¥{balance:.2f} 元"
                ),
                booking_record=booking_record,
                balance_after=pay_result.get("balance"),
            )
        else:
            amount = (booking_record.total_price or 0) / 100
            balance = pay_result.get("balance", 0) / 100
            return BookingResult(
                success=False, action="pay",
                message=(
                    f"支付失败：{pay_result.get('message', '余额不足')}\n"
                    f"订单金额：¥{amount:.2f} 元\n"
                    f"当前余额：¥{balance:.2f} 元\n"
                    f"请联系管理员充值后再支付"
                ),
                error_code="insufficient_balance",
                booking_record=booking_record,
                balance_after=pay_result.get("balance"),
            )

    def _submit_reimbursement(self, user_id: str, booking_record: BookingRecord) -> None:
        """支付成功后尽力而为地发起预订后报销（失败仅记录日志，不影响支付）。"""
        try:
            applicant_name = None
            try:
                profile = self.account_service.get_traveler_profile(user_id)
                if isinstance(profile, dict):
                    applicant_name = profile.get("name")
                elif isinstance(profile, list) and profile:
                    applicant_name = profile[0].get("name")
            except Exception:
                pass

            from services.reimbursement_service import ReimbursementService
            ReimbursementService(self.db).submit_for_booking(
                user_id, booking_record, applicant_name=applicant_name
            )
        except Exception:
            logger.exception(
                f"预订后报销发起失败(不影响支付): user={user_id} "
                f"booking={getattr(booking_record, 'id', '?')}"
            )

    def _load_traveler(
        self, user_id: str
    ) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        从账户解密 traveler_profile，返回 (tourists_list, contact_dict)。
        支持单人或多人 JSON 结构：
          单人: {"name":"张三", "mobile":"138...", "cert_type":"id", "cert_no":"..."}
          多人: [{"name":..., ...}, ...]
        """
        profile = self.account_service.get_traveler_profile(user_id)
        if not profile:
            return [], {}

        if isinstance(profile, dict):
            tourists = [profile]
        elif isinstance(profile, list):
            tourists = profile
        else:
            return [], {}

        # 第一位乘客作为联系人
        contact = {
            "name": tourists[0].get("name", ""),
            "mobile": tourists[0].get("mobile", ""),
        }
        return tourists, contact

    @staticmethod
    def _check_params(service_type: str, entities: Dict[str, Any]) -> List[str]:
        """返回缺失的必填字段名列表，为空表示参数完整。"""
        required = _REQUIRED_SEARCH_PARAMS.get(service_type, [])
        return [f for f in required if not entities.get(f)]

    @staticmethod
    def _missing_param_hint(missing: List[str]) -> str:
        """把缺失字段名转为友好提示。"""
        label_map = {
            "departure_city":  "出发城市",
            "arrival_city":    "目的地城市",
            "departure_date":  "出发日期",
            "return_date":     "返程日期",
            "checkin_date":    "入住日期",
            "checkout_date":   "退房日期",
            "passenger_count": "乘客数量",
        }
        names = [label_map.get(f, f) for f in missing]
        return f"还需要以下信息：{'、'.join(names)}"

    @staticmethod
    def _extract_items(result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从美团响应里提取条目列表，兼容多种字段名。"""
        if not result:
            return []
        data = result.get("result") or result.get("data") or {}
        for key in ("items", "rows", "list", "flightList", "trainList", "hotelList", "tickets"):
            v = data.get(key) if isinstance(data, dict) else None
            if isinstance(v, list):
                return v
        return []

    @staticmethod
    def _format_search_result(service_type: str, items: List[Dict[str, Any]]) -> str:
        """格式化搜索结果为微信文本（最多展示5条）。"""
        if not items:
            return "抱歉，没有找到符合条件的结果，请尝试调整查询条件。"

        top = items[:5]
        rest = len(items) - len(top)

        if service_type == "flight":
            lines = [f"为您找到 {len(items)} 个航班："]
            for i, it in enumerate(top, 1):
                lines.append(
                    f"{i}. {it.get('airline', '')} {it.get('flightNo') or it.get('flight_no', '')} "
                    f"{it.get('departureTime') or it.get('departure_time', '')} → "
                    f"{it.get('arrivalTime') or it.get('arrival_time', '')}  "
                    f"¥{it.get('price', 'N/A')}"
                )

        elif service_type == "hotel":
            lines = [f"为您找到 {len(items)} 家酒店："]
            for i, it in enumerate(top, 1):
                star = it.get("starLevel") or it.get("star", 0)
                lines.append(
                    f"{i}. {it.get('hotelName') or it.get('name', '')} "
                    f"{'⭐' * int(star) if star else ''}  "
                    f"¥{it.get('price', 'N/A')}/晚"
                )

        elif service_type == "train":
            lines = [f"为您找到 {len(items)} 趟列车："]
            for i, it in enumerate(top, 1):
                lines.append(
                    f"{i}. {it.get('trainNum') or it.get('train_no', '')} "
                    f"{it.get('departureTime') or it.get('departure_time', '')} → "
                    f"{it.get('arrivalTime') or it.get('arrival_time', '')}  "
                    f"¥{it.get('price', 'N/A')}"
                )

        elif service_type == "ticket":
            lines = [f"为您找到 {len(items)} 个景点："]
            for i, it in enumerate(top, 1):
                lines.append(
                    f"{i}. {it.get('productName') or it.get('name', '')}  "
                    f"¥{it.get('price', 'N/A')}"
                )

        else:
            lines = [f"为您找到 {len(items)} 条结果："]
            for i, it in enumerate(top, 1):
                name = it.get("name") or it.get("productName") or it.get("title", f"结果{i}")
                price = it.get("price", "N/A")
                lines.append(f"{i}. {name}  ¥{price}")

        if rest > 0:
            lines.append(f"……还有 {rest} 条结果")

        lines.append("\n如需预订请告诉我序号，或直接说「帮我订第1个」")
        return "\n".join(lines)
