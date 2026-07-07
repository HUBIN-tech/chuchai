"""
微信消息处理服务

职责：
- 接收微信入站消息
- 校验用户账户(账户不存在或已禁用时返回友好提示)
- 使用 Claude 进行意图识别和实体提取
- 管理多轮对话上下文
- 调用业务服务执行查询/预订
- 持久化对话历史
- 通过 cc2wechat 发送回执
"""
import logging
import json
import uuid
from typing import Optional, Dict, Any

from sqlalchemy.orm import Session

from services.account_service import AccountService
from services.meituan_service import MeituanService
from services.wallet_service import WalletService
from services.intent_service import IntentService
from services.conversation_manager import ConversationManager
from services.booking_orchestrator import BookingOrchestrator
from integrations.cc2wechat import CC2WechatClient, get_cc2wechat_client, CC2WechatError
from database.models.conversation import ConversationHistory
from core.exceptions import (
    AccountNotFoundError,
    AccountDisabledError,
    MeituanAPIError,
    BusinessTripException,
)
from schemas.wechat import WechatIncomingMessage, WechatProcessResult

logger = logging.getLogger(__name__)


WELCOME_TEXT = (
    "你好,我是出差助理。你可以告诉我你的差旅需求,例如:\n"
    "- 帮我查 6 月 25 日深圳到北京的机票\n"
    "- 北京 6/25-6/27 的 4 星酒店\n"
    "- 我的订单"
)


class WechatService:
    """微信消息处理服务"""

    def __init__(
        self,
        db: Session,
        cc2wechat: Optional[CC2WechatClient] = None,
        intent_service: Optional[IntentService] = None,
    ):
        self.db = db
        self.account_service = AccountService(db)
        self.meituan_service = MeituanService(db)
        self.wallet_service = WalletService(db)
        self.conversation_manager = ConversationManager(db)
        self.booking_orchestrator = BookingOrchestrator(db)
        self.cc2wechat = cc2wechat or get_cc2wechat_client()

        # 初始化 Claude 意图识别服务
        try:
            self.intent_service = intent_service or IntentService()
            self.use_claude = True
            logger.info("Claude 意图识别服务已启用")
        except Exception as e:
            logger.warning(f"Claude 意图识别服务初始化失败，将使用降级模式: {str(e)}")
            self.intent_service = None
            self.use_claude = False

    # ==================== 公共入口 ====================

    def handle_incoming(self, message: WechatIncomingMessage) -> WechatProcessResult:
        """
        处理入站微信消息

        Args:
            message: 微信入站消息对象

        Returns:
            处理结果
        """
        session_id = message.session_id or self._new_session_id()
        user_id = message.user_id
        content = (message.content or "").strip()

        logger.info(f"收到微信消息: user={user_id} session={session_id} content={content}")

        # 记录用户消息
        self._save_history(
            user_id=user_id,
            session_id=session_id,
            message_type="user",
            content=content,
        )

        # 验证账户状态
        try:
            self.account_service.get_account(user_id, check_status=True)
        except AccountNotFoundError:
            return self._reply_and_return(
                user_id=user_id,
                session_id=session_id,
                reply="账户尚未开通,请联系管理员开通微信出差助理服务。",
                intent="account_missing",
                success=False,
                error="account_not_found",
            )
        except AccountDisabledError:
            return self._reply_and_return(
                user_id=user_id,
                session_id=session_id,
                reply="您的账户已被禁用,如需恢复请联系管理员。",
                intent="account_disabled",
                success=False,
                error="account_disabled",
            )

        # 获取或创建会话上下文
        session = self.conversation_manager.get_or_create_session(session_id, user_id)

        # 使用 Claude 进行意图识别
        try:
            # 构建上下文（包含历史消息和已收集的实体），剔除内部键（如 _search_cache）
            context = {
                "history": self.conversation_manager.get_history(session_id, limit=5),
                "entities": {
                    k: v for k, v in session.entities.items()
                    if not k.startswith("_")
                },
            }

            intent_result = self.intent_service.parse_intent(content, context)
            intent = intent_result.intent
            entities = intent_result.entities

            logger.info(
                f"意图识别结果: intent={intent}, entities={entities}, "
                f"confidence={intent_result.confidence}"
            )

            # 更新会话上下文
            self.conversation_manager.update_context(
                session_id=session_id,
                intent=intent,
                entities=entities,
            )

            # 搜索结果跨轮次选择：若上一轮已缓存搜索结果，且本轮是预订/选序号，
            # 则把所选条目的标识字段注入实体，并改写为对应 *_booking 意图。
            intent, entities, selection_applied, selection_error = (
                self._apply_search_selection(session_id, intent, entities, content)
            )
            if selection_error:
                return self._reply_and_return(
                    user_id=user_id,
                    session_id=session_id,
                    reply=selection_error,
                    intent=intent,
                    success=True,
                )

            if not selection_applied:
                # 如果需要澄清，直接返回澄清问题
                if intent_result.clarification_needed and intent_result.clarification_question:
                    return self._reply_and_return(
                        user_id=user_id,
                        session_id=session_id,
                        reply=intent_result.clarification_question,
                        intent=intent,
                        success=True,
                    )

                # 检查信息是否完整
                if not self.conversation_manager.is_complete(session_id):
                    # 生成追问
                    clarification = self.conversation_manager.generate_clarification(session_id)
                    if clarification:
                        return self._reply_and_return(
                            user_id=user_id,
                            session_id=session_id,
                            reply=clarification,
                            intent=intent,
                            success=True,
                        )

                # 使用会话累积的实体进行分派（支持多轮逐步补全），剔除内部键
                session = self.conversation_manager.get_context(session_id)
                if session:
                    entities = {
                        k: v for k, v in session.entities.items()
                        if not k.startswith("_")
                    }

        except BusinessTripException as e:
            logger.error(f"意图识别失败: {str(e)}")
            # 降级处理
            intent = "unknown"
            entities = {}

        # 路由到处理方法
        try:
            reply = self._dispatch(user_id, session_id, intent, entities, content)
        except MeituanAPIError as e:
            logger.error(f"美团API失败: {str(e)}")
            reply = f"查询失败: {str(e)}"
            return self._reply_and_return(
                user_id=user_id,
                session_id=session_id,
                reply=reply,
                intent=intent,
                success=False,
                error=str(e),
            )
        except BusinessTripException as e:
            logger.error(f"业务异常: {str(e)}")
            return self._reply_and_return(
                user_id=user_id,
                session_id=session_id,
                reply=f"处理失败: {str(e)}",
                intent=intent,
                success=False,
                error=str(e),
            )
        except Exception as e:
            logger.exception(f"未知异常: {str(e)}")
            return self._reply_and_return(
                user_id=user_id,
                session_id=session_id,
                reply="抱歉,服务暂时不可用,请稍后再试。",
                intent=intent,
                success=False,
                error=str(e),
            )

        return self._reply_and_return(
            user_id=user_id,
            session_id=session_id,
            reply=reply,
            intent=intent,
            success=True,
        )

    # ==================== 内部方法 ====================

    def _dispatch(
        self,
        user_id: str,
        session_id: str,
        intent: str,
        entities: Dict[str, Any],
        raw_content: str,
    ) -> str:
        """根据意图分派处理"""
        if intent == "help" or not raw_content:
            return WELCOME_TEXT

        if intent == "booking_list":
            return self._handle_booking_list(user_id)

        if intent == "wallet_balance":
            return self._handle_wallet_balance(user_id)

        if self._is_approval_query(intent, raw_content):
            return self._handle_approval_status(user_id)

        if intent in ["flight_search", "hotel_search", "train_search",
                      "ticket_search", "cruise_search", "holiday_search"]:
            result = self.booking_orchestrator.handle_search(user_id, intent, entities)
            # 缓存搜索结果（仅展示的前5条），供下一轮"订第N个"引用
            if result.success and result.search_items:
                service_type = intent.rsplit("_", 1)[0]  # flight_search -> flight
                self.conversation_manager.update_context(
                    session_id=session_id,
                    entities={
                        "_search_cache": {
                            "service_type": service_type,
                            "items": result.search_items[:5],
                            "search_params": {
                                k: v for k, v in entities.items()
                                if not k.startswith("_")
                            },
                        }
                    },
                )
            return result.message

        if intent in ["flight_booking", "hotel_booking", "train_booking",
                      "ticket_booking", "cruise_booking", "holiday_booking"]:
            auto_pay = bool(entities.get("auto_pay"))
            result = self.booking_orchestrator.handle_booking(user_id, intent, entities, auto_pay)
            # 预订成功后清空搜索缓存，避免后续误引用过期结果
            if result.success:
                self.conversation_manager.update_context(
                    session_id=session_id,
                    entities={"_search_cache": None},
                )
            return result.message

        if intent == "booking_payment":
            return self._handle_payment(user_id, entities)

        if intent == "cancel_booking":
            return self._handle_cancel(user_id, entities)

        # 未识别的意图
        return '抱歉，我没太明白您的意思。您可以说"帮助"查看功能介绍。'

    def _handle_booking_list(self, user_id: str) -> str:
        """查询用户订单列表"""
        try:
            records = self.meituan_service.get_user_bookings(user_id, limit=5)
            if not records:
                return "您还没有任何预订记录。"

            type_label = {
                "flight": "机票", "hotel": "酒店",
                "train": "火车票", "ticket": "门票",
                "cruise": "邮轮", "holiday": "度假",
            }
            status_label = {
                "pending": "待确认", "confirmed": "已确认",
                "paid": "已支付", "completed": "已完成", "cancelled": "已取消",
            }
            lines = ["您的近期订单："]
            for r in records:
                lines.append(
                    f"- [{type_label.get(r.booking_type, r.booking_type)}] "
                    f"{r.created_at.strftime('%m/%d')} "
                    f"{status_label.get(r.order_status, r.order_status)}"
                )
            return "\n".join(lines)

        except Exception as e:
            logger.exception(f"查询订单失败: {e}")
            return "查询订单失败，请稍后再试。"

    _APPROVAL_KEYWORDS = ("审批", "审核", "批了吗", "批没批", "通过了吗", "批准", "过了吗")

    def _is_approval_query(self, intent: str, raw_content: str) -> bool:
        """判断是否在查询审批状态。"""
        if intent in ("approval_status", "approval_query"):
            return True
        text = raw_content or ""
        return any(kw in text for kw in self._APPROVAL_KEYWORDS)

    def _handle_approval_status(self, user_id: str) -> str:
        """查询并同步该用户的钉钉审批状态。"""
        try:
            from services.prebook_approval_service import PrebookApprovalService
            results = PrebookApprovalService(self.db).sync_pending_for_user(user_id)
        except Exception as e:
            logger.exception(f"查询审批状态失败: {e}")
            return "查询审批状态失败，请稍后再试。"

        if not results:
            return "您当前没有待审批的订单。"

        approved = sum(1 for r in results if r.get("status") == "approved")
        rejected = sum(1 for r in results if r.get("status") == "rejected")
        pending = sum(1 for r in results if r.get("status") == "pending")
        lines = [f"已为您同步 {len(results)} 笔审批："]
        if approved:
            lines.append(f"- {approved} 笔已通过，已自动扣款出票（详情见单独通知）")
        if rejected:
            lines.append(f"- {rejected} 笔被驳回，相关订单已取消")
        if pending:
            lines.append(f"- {pending} 笔仍在审批中，请耐心等待")
        return "\n".join(lines)

    def _handle_wallet_balance(self, user_id: str) -> str:
        """查询钱包余额"""
        try:
            balance = self.wallet_service.get_balance(user_id)
            msg = f"您的预存账户余额为：¥{balance/100:.2f} 元"
            if balance <= 0:
                msg += "\n余额为 0，请联系管理员为您的账户预存充值后再下单。"
            return msg
        except Exception as e:
            logger.exception(f"查询余额失败: {e}")
            return "查询余额失败，请稍后再试。"

    # ==================== 搜索结果跨轮次选择 ====================

    # 各意图对应的美团 service_type 已在 booking_orchestrator 中维护，
    # 此处仅做选择序号解析与标识字段抽取。
    _CN_NUM = {
        "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
        "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    }

    def _apply_search_selection(
        self,
        session_id: str,
        intent: str,
        entities: Dict[str, Any],
        raw_content: str,
    ):
        """根据会话缓存的搜索结果解析用户的选择。

        Returns:
            (intent, entities, applied, error)
            - applied=True 表示已改写为 *_booking 意图并注入所选条目标识；
            - error 非空表示序号非法，应直接回复该错误。
        """
        ctx = self.conversation_manager.get_context(session_id)
        if not ctx:
            return intent, entities, False, None
        cache = ctx.entities.get("_search_cache")
        if not cache or not cache.get("items"):
            return intent, entities, False, None

        service_type = cache["service_type"]
        items = cache["items"]
        index = self._parse_selection_index(raw_content)

        is_booking = intent.endswith("_booking")
        # 仅在「明确预订」或「疑似选序号且意图未明确」时才走选择→预订
        if not (is_booking or (index is not None and intent in ("unknown", "help", "booking_detail"))):
            return intent, entities, False, None

        if index is None:
            index = 0  # 默认选第 1 个（通常为最低价）
        if index < 0 or index >= len(items):
            return intent, entities, False, (
                f"序号超出范围，请回复 1-{len(items)} 之间的序号。"
            )

        chosen = items[index]
        identifiers = self._identifiers_from_item(service_type, chosen)
        # 合并：缓存的搜索参数 < 会话其他实体 < 本轮实体 < 所选条目标识
        search_params = cache.get("search_params", {})
        base = {k: v for k, v in ctx.entities.items() if not k.startswith("_")}
        new_entities = {**search_params, **base, **entities, **identifiers}
        new_intent = f"{service_type}_booking"
        logger.info(
            f"搜索结果选择: session={session_id} 选中第{index+1}项 -> "
            f"intent={new_intent} identifiers={identifiers}"
        )
        return new_intent, new_entities, True, None

    def _parse_selection_index(self, text: str) -> Optional[int]:
        """从用户消息解析 0 基的选择序号；无法解析返回 None。"""
        import re

        t = (text or "").strip()
        if not t:
            return None

        # 第N个 / 第一个 / 第1
        m = re.search(r"第\s*([0-9]+|[一二两三四五六七八九十])\s*个?", t)
        if m:
            g = m.group(1)
            n = int(g) if g.isdigit() else self._CN_NUM.get(g)
            if n and n > 0:
                return n - 1

        # 订/定/要/预订/选/来/买 + 数字
        m = re.search(r"(?:订|定|要|预订|选|来|买)\s*(?:第)?\s*([0-9]+)\s*个?", t)
        if m:
            n = int(m.group(1))
            if n > 0:
                return n - 1

        # 纯阿拉伯数字
        if re.fullmatch(r"[0-9]+", t):
            n = int(t)
            if n > 0:
                return n - 1

        # 纯中文数字
        if t in self._CN_NUM:
            return self._CN_NUM[t] - 1

        return None

    @staticmethod
    def _identifiers_from_item(service_type: str, item: Dict[str, Any]) -> Dict[str, Any]:
        """从缓存的搜索条目抽取下单所需标识字段（兼容多种美团字段名）。"""
        def pick(*keys):
            for k in keys:
                v = item.get(k)
                if v not in (None, ""):
                    return v
            return None

        out: Dict[str, Any] = {}
        if service_type == "flight":
            out["flight_no"] = pick("flightNo", "flight_no")
        elif service_type == "hotel":
            out["hotel_id"] = pick("hotelId", "hotel_id", "id")
        elif service_type == "train":
            out["train_num"] = pick("trainNum", "train_no", "train_num")
        elif service_type == "ticket":
            out["product_id"] = pick("productId", "product_id")
            out["resource_id"] = pick("resId", "resource_id")
            name = pick("productName", "name")
            if name:
                out["scenic_name"] = name
        elif service_type in ("cruise", "holiday"):
            out["product_id"] = pick("productId", "product_id", "id")

        price = pick("price")
        if price is not None:
            out["price"] = price

        return {k: v for k, v in out.items() if v is not None}

    def _handle_cancel(self, user_id: str, entities: Dict[str, Any]) -> str:
        """处理取消订单意图，定位订单后委托给编排器。"""
        from database.models.booking_record import BookingRecord

        booking_id = entities.get("booking_id")
        order_id = entities.get("order_id")
        record = None

        try:
            if booking_id:
                record = (
                    self.db.query(BookingRecord)
                    .filter_by(id=int(booking_id), user_id=user_id)
                    .first()
                )
            elif order_id:
                record = (
                    self.db.query(BookingRecord)
                    .filter_by(order_id=str(order_id), user_id=user_id)
                    .first()
                )
        except ValueError:
            return f"无效的订单号：{booking_id or order_id}"
        except Exception as e:
            logger.exception(f"查询订单失败: {e}")
            return f"查询订单失败：{e}"

        if (booking_id or order_id) and not record:
            return f"订单不存在：{booking_id or order_id}"

        # 未指定订单则取消最近一笔可取消的订单
        if not record:
            record = (
                self.db.query(BookingRecord)
                .filter(
                    BookingRecord.user_id == user_id,
                    BookingRecord.order_status != "cancelled",
                )
                .order_by(BookingRecord.created_at.desc())
                .first()
            )
            if not record:
                return "您没有可取消的订单。"

        result = self.booking_orchestrator.handle_cancel(user_id, record)
        return result.message

    def _handle_payment(self, user_id: str, entities: Dict[str, Any]) -> str:
        """处理支付意图，查找订单后委托给编排器。"""
        from database.models.booking_record import BookingRecord

        booking_id = entities.get("booking_id")
        order_id = entities.get("order_id")
        booking_record = None

        if not booking_id and not order_id:
            unpaid = (
                self.db.query(BookingRecord)
                .filter_by(user_id=user_id, payment_status="unpaid")
                .order_by(BookingRecord.created_at.desc())
                .limit(5)
                .all()
            )
            if not unpaid:
                return "您没有待支付的订单。"
            if len(unpaid) > 1:
                type_label = {
                    "flight": "机票", "hotel": "酒店",
                    "train": "火车票", "ticket": "门票",
                }
                lines = ["您有多个待支付订单，请指定要支付的订单："]
                for r in unpaid:
                    lines.append(
                        f"- {r.order_id or f'订单{r.id}'}: "
                        f"{type_label.get(r.booking_type, r.booking_type)} "
                        f"¥{r.total_price/100:.2f} 元"
                    )
                lines.append("\n请回复：支付订单 [订单号]")
                return "\n".join(lines)
            booking_record = unpaid[0]
        else:
            try:
                if booking_id:
                    booking_record = (
                        self.db.query(BookingRecord)
                        .filter_by(id=int(booking_id), user_id=user_id)
                        .first()
                    )
                elif order_id:
                    booking_record = (
                        self.db.query(BookingRecord)
                        .filter_by(order_id=order_id, user_id=user_id)
                        .first()
                    )
                if not booking_record:
                    return f"订单不存在：{booking_id or order_id}"
            except ValueError:
                return f"无效的订单号：{booking_id or order_id}"
            except Exception as e:
                logger.exception(f"查询订单失败: {e}")
                return f"查询订单失败：{e}"

        result = self.booking_orchestrator.handle_payment(user_id, booking_record)
        return result.message

    def _new_session_id(self) -> str:
        return uuid.uuid4().hex

    def _save_history(
        self,
        user_id: str,
        session_id: str,
        message_type: str,
        content: str,
        intent: Optional[str] = None,
        entities: Optional[Dict[str, Any]] = None,
    ) -> None:
        """保存对话历史(失败不影响主流程)"""
        try:
            history = ConversationHistory(
                user_id=user_id,
                session_id=session_id,
                message_type=message_type,
                content=content,
                intent=intent,
                entities=json.dumps(entities, ensure_ascii=False) if entities else None,
            )
            self.db.add(history)
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.warning(f"保存对话历史失败: {str(e)}")

    def _reply_and_return(
        self,
        user_id: str,
        session_id: str,
        reply: str,
        intent: Optional[str],
        success: bool = True,
        error: Optional[str] = None,
    ) -> WechatProcessResult:
        """记录助手回复并通过cc2wechat下发"""
        self._save_history(
            user_id=user_id,
            session_id=session_id,
            message_type="assistant",
            content=reply,
            intent=intent,
        )

        try:
            self.cc2wechat.send_text(user_id, reply)
        except CC2WechatError as e:
            logger.warning(f"发送微信消息失败,仅落库: {str(e)}")

        return WechatProcessResult(
            success=success,
            user_id=user_id,
            session_id=session_id,
            intent=intent,
            reply=reply,
            error=error,
        )
