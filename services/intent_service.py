"""
Claude 意图识别服务

职责：
- 调用 Claude API 解析用户自然语言意图
- 提取关键实体（日期、城市、人数等）
- 评估识别置信度
- 生成澄清问题（当信息不足时）
"""
import os
import json
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime
from anthropic import Anthropic, APIError

from core.exceptions import BusinessTripException
from services.entity_extractor import EntityExtractor
from config import settings

logger = logging.getLogger(__name__)


class IntentResult:
    """意图识别结果"""

    def __init__(
        self,
        intent: str,
        entities: Dict[str, Any],
        confidence: float,
        clarification_needed: bool = False,
        clarification_question: Optional[str] = None,
        raw_response: Optional[str] = None,
    ):
        self.intent = intent
        self.entities = entities
        self.confidence = confidence
        self.clarification_needed = clarification_needed
        self.clarification_question = clarification_question
        self.raw_response = raw_response

    def __repr__(self):
        return (
            f"IntentResult(intent={self.intent}, "
            f"entities={self.entities}, "
            f"confidence={self.confidence})"
        )


class IntentService:
    """Claude 意图识别服务"""

    # 支持的意图类型
    SUPPORTED_INTENTS = [
        "flight_search",      # 机票查询
        "hotel_search",       # 酒店查询
        "train_search",       # 火车票查询
        "ticket_search",      # 景点门票查询
        "cruise_search",      # 邮轮查询
        "holiday_search",     # 度假产品查询
        "flight_booking",     # 预订机票
        "hotel_booking",      # 预订酒店
        "train_booking",      # 预订火车票
        "ticket_booking",     # 预订门票
        "booking_payment",    # 支付订单
        "booking_list",       # 查看订单列表
        "booking_detail",     # 查看订单详情
        "wallet_balance",     # 查询钱包余额
        "help",              # 帮助信息
        "cancel_booking",    # 取消订单
        "unknown",           # 无法识别
    ]

    # 实体类型定义
    ENTITY_TYPES = {
        "departure_city": "出发城市",
        "arrival_city": "目的地城市",
        "departure_date": "出发日期",
        "return_date": "返程日期",
        "checkin_date": "入住日期",
        "checkout_date": "退房日期",
        "passenger_count": "乘客数量",
        "room_count": "房间数量",
        "hotel_star": "酒店星级",
        "seat_type": "座位类型",
        "price_range": "价格区间",
        "booking_id": "订单号",
        "product_id": "产品ID",
        "confirm_booking": "确认预订",
        "auto_pay": "自动支付",
    }

    def __init__(self, api_key: Optional[str] = None):
        """
        初始化 Claude 客户端

        Args:
            api_key: Anthropic API Key，默认从环境变量读取
        """
        self.api_key = api_key or settings.ANTHROPIC_API_KEY or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise BusinessTripException("未配置 ANTHROPIC_API_KEY")

        self.client = Anthropic(api_key=self.api_key)
        self.model = settings.CLAUDE_MODEL or os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
        self._extractor = EntityExtractor()

    # 强制结构化输出的工具定义（tool_use），消除自由文本 JSON 解析风险
    INTENT_TOOL = {
        "name": "report_intent",
        "description": "返回用户消息的意图识别与实体提取结果",
        "input_schema": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": SUPPORTED_INTENTS,
                    "description": "识别出的意图类型",
                },
                "entities": {
                    "type": "object",
                    "description": "提取的实体键值对（如 departure_city、departure_date 等）",
                    "additionalProperties": True,
                },
                "confidence": {
                    "type": "number",
                    "description": "识别置信度 0.0-1.0",
                },
                "clarification_needed": {
                    "type": "boolean",
                    "description": "信息是否不足需要追问",
                },
                "clarification_question": {
                    "type": ["string", "null"],
                    "description": "需要追问时的问题文本，否则为 null",
                },
                "reasoning": {
                    "type": "string",
                    "description": "简短推理说明",
                },
            },
            "required": ["intent", "entities", "confidence"],
        },
    }

    def parse_intent(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> IntentResult:
        """
        解析用户意图

        Args:
            user_message: 用户消息文本
            context: 对话上下文（历史消息、已提取的实体等）

        Returns:
            IntentResult: 意图识别结果
        """
        if not user_message or not user_message.strip():
            return IntentResult(
                intent="unknown",
                entities={},
                confidence=0.0,
                clarification_needed=True,
                clarification_question="请问有什么可以帮您？",
            )

        try:
            prompt = self._build_prompt(user_message, context)
            data = self._call_claude(prompt)
            if not data:
                # 未取得结构化结果，降级到关键词匹配
                return self._fallback_parse(user_message)
            return self._finalize(data, user_message)
        except APIError as e:
            logger.error(f"Claude API 调用失败: {str(e)}")
            raise BusinessTripException(f"意图识别服务异常: {str(e)}")
        except Exception as e:
            logger.exception(f"意图解析失败: {str(e)}")
            # 降级到简单关键词匹配
            return self._fallback_parse(user_message)

    def _build_prompt(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """构建 Claude Prompt"""
        today = datetime.now().strftime("%Y-%m-%d")
        context = context or {}

        # 上下文信息
        context_info = ""
        if context.get("history"):
            context_info = "\n上下文对话历史:\n"
            for msg in context["history"][-3:]:  # 只取最近3条
                context_info += f"- {msg.get('role', 'user')}: {msg.get('content', '')}\n"

        if context.get("entities"):
            context_info += f"\n已提取的实体: {json.dumps(context['entities'], ensure_ascii=False)}\n"

        prompt = f"""你是一个出差助理的意图识别引擎。请分析用户消息，识别意图并提取关键实体。

当前日期: {today}

支持的意图类型:
- flight_search: 查询机票
- hotel_search: 查询酒店
- train_search: 查询火车票
- ticket_search: 查询景点门票
- cruise_search: 查询邮轮
- holiday_search: 查询度假产品
- flight_booking: 预订机票（用户明确表示要"订"、"预订"、"买"机票）
- hotel_booking: 预订酒店
- train_booking: 预订火车票
- ticket_booking: 预订门票
- booking_payment: 支付订单（用户说"支付"、"付款"、"确认支付"）
- booking_list: 查看订单列表
- booking_detail: 查看订单详情
- wallet_balance: 查询钱包余额（用户问"余额"、"钱包"）
- cancel_booking: 取消订单
- help: 帮助/功能介绍
- unknown: 无法识别

可提取的实体类型:
- departure_city: 出发城市（如"深圳"）
- arrival_city: 目的地城市（如"北京"）
- departure_date: 出发日期（YYYY-MM-DD格式，相对日期需转换，如"明天"->具体日期）
- return_date: 返程日期（YYYY-MM-DD格式）
- checkin_date: 入住日期（YYYY-MM-DD格式）
- checkout_date: 退房日期（YYYY-MM-DD格式）
- passenger_count: 乘客数量（整数）
- room_count: 房间数量（整数）
- hotel_star: 酒店星级（3/4/5）
- seat_type: 座位类型（经济舱/商务舱/一等座/二等座）
- price_range: 价格区间（如"1000-2000"）
- booking_id: 订单号
- product_id: 产品ID（从搜索结果选择的具体产品）
- confirm_booking: 确认预订（true/false）
- auto_pay: 自动支付（true/false）
{context_info}

用户消息: "{user_message}"

请调用 report_intent 工具返回分析结果（intent / entities / confidence / clarification_needed / clarification_question / reasoning）。

注意事项:
1. 日期解析规则：
   - "明天" -> {(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + __import__('datetime').timedelta(days=1)).strftime('%Y-%m-%d')}
   - "后天" -> {(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + __import__('datetime').timedelta(days=2)).strftime('%Y-%m-%d')}
   - "下周一" -> 计算下周一的日期
   - "6月25号" -> {datetime.now().year}-06-25
2. 城市名需要补全（如"深圳"统一为完整城市名）
3. 区分查询和预订意图：
   - "查一下"、"看看"、"有什么" -> search 意图
   - "订"、"预订"、"买"、"帮我订" -> booking 意图
4. 支付意图识别：
   - 明确说"支付"、"付款"、"确认支付" -> booking_payment
   - 如果用户在预订时说"直接支付"、"自动支付"，设置 auto_pay=true
5. 如果关键信息缺失（如查机票但没有出发地），设置 clarification_needed=true 并生成追问
6. confidence 范围 0.0-1.0，低于0.7时设为unknown意图
"""
        return prompt

    def _call_claude(self, prompt: str) -> Optional[Dict[str, Any]]:
        """调用 Claude API（强制 tool_use 结构化输出），返回结果字典；无结构化结果时返回 None。"""
        logger.info("调用 Claude API 进行意图识别...")

        message = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            tools=[self.INTENT_TOOL],
            tool_choice={"type": "tool", "name": "report_intent"},
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        )

        # 从返回内容中取出 tool_use 块的结构化输入
        try:
            for block in message.content:
                if getattr(block, "type", None) == "tool_use":
                    data = dict(block.input)
                    logger.debug(f"Claude tool_use 结果: {data}")
                    return data
        except TypeError:
            # message.content 非可迭代（异常响应）
            pass

        logger.warning("Claude 未返回 tool_use 结构化结果，将降级处理")
        return None

    def _finalize(self, data: Dict[str, Any], user_message: str) -> IntentResult:
        """校验结构化结果、做置信度门控与实体归一化，生成 IntentResult。"""
        intent = data.get("intent", "unknown")
        entities = data.get("entities", {}) or {}
        confidence = float(data.get("confidence", 0.0))
        clarification_needed = data.get("clarification_needed", False)
        clarification_question = data.get("clarification_question")

        # 验证意图类型
        if intent not in self.SUPPORTED_INTENTS:
            logger.warning(f"未知意图类型: {intent}, 降级为 unknown")
            intent = "unknown"
            confidence = 0.0

        # 低置信度时设为 unknown
        if confidence < 0.7:
            intent = "unknown"
            clarification_needed = True
            if not clarification_question:
                clarification_question = "抱歉，我没太明白您的意思，能否详细说明一下？"

        # 后置实体归一化（日期、城市、人数、舱位等）
        if entities:
            try:
                entities = self._extractor.normalize(entities)
            except Exception as e:
                logger.warning(f"实体归一化失败，使用原始实体: {e}")

        return IntentResult(
            intent=intent,
            entities=entities,
            confidence=confidence,
            clarification_needed=clarification_needed,
            clarification_question=clarification_question,
            raw_response=json.dumps(data, ensure_ascii=False),
        )

    def _parse_response(self, response: str, user_message: str) -> IntentResult:
        """解析 Claude 自由文本响应（兼容旧路径/降级用），清理 markdown 后走 _finalize。"""
        try:
            # 清理可能的 markdown 标记
            response = response.strip()
            if response.startswith("```json"):
                response = response[7:]
            if response.startswith("```"):
                response = response[3:]
            if response.endswith("```"):
                response = response[:-3]
            response = response.strip()

            data = json.loads(response)
            return self._finalize(data, user_message)

        except json.JSONDecodeError as e:
            logger.error(f"JSON 解析失败: {str(e)}, 响应: {response}")
            return self._fallback_parse(user_message)
        except Exception as e:
            logger.exception(f"响应解析失败: {str(e)}")
            return self._fallback_parse(user_message)

    def _fallback_parse(self, user_message: str) -> IntentResult:
        """降级解析：简单关键词匹配"""
        import re

        user_message_lower = user_message.lower()

        # 简单规则匹配
        if re.search(r"(机票|航班|飞)", user_message):
            return IntentResult("flight_search", {}, 0.6)
        elif re.search(r"(酒店|住宿|宾馆)", user_message):
            return IntentResult("hotel_search", {}, 0.6)
        elif re.search(r"(火车|高铁|动车)", user_message):
            return IntentResult("train_search", {}, 0.6)
        elif re.search(r"(门票|景点|景区)", user_message):
            return IntentResult("ticket_search", {}, 0.6)
        elif re.search(r"(订单|预订记录)", user_message):
            return IntentResult("booking_list", {}, 0.7)
        elif re.search(r"(帮助|help|功能)", user_message):
            return IntentResult("help", {}, 0.8)
        else:
            return IntentResult(
                intent="unknown",
                entities={},
                confidence=0.0,
                clarification_needed=True,
                clarification_question="抱歉，我没太明白您的意思。您可以说'帮助'查看功能介绍。",
            )
