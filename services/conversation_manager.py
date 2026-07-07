"""
对话状态管理器

职责：
- 管理多轮对话会话状态
- 维护上下文实体信息
- 判断信息收集完整性
- 提供上下文历史查询
"""
import json
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from database.models.conversation import ConversationHistory

logger = logging.getLogger(__name__)


class SessionContext:
    """会话上下文"""

    def __init__(self, session_id: str, user_id: str):
        self.session_id = session_id
        self.user_id = user_id
        self.intent: Optional[str] = None
        self.entities: Dict[str, Any] = {}
        self.created_at = datetime.now()
        self.updated_at = datetime.now()
        self.turn_count = 0

    def update(self, intent: Optional[str] = None, entities: Optional[Dict[str, Any]] = None):
        """更新上下文"""
        if intent:
            self.intent = intent
        if entities:
            self.entities.update(entities)
        self.updated_at = datetime.now()
        self.turn_count += 1

    def get(self, key: str, default: Any = None) -> Any:
        """获取实体值"""
        return self.entities.get(key, default)

    def set(self, key: str, value: Any):
        """设置实体值"""
        self.entities[key] = value
        self.updated_at = datetime.now()

    def to_dict(self) -> Dict[str, Any]:
        """序列化为字典"""
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "intent": self.intent,
            "entities": self.entities,
            "turn_count": self.turn_count,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class ConversationManager:
    """对话状态管理器

    注意：内存会话缓存 `_sessions` 为**类级共享**，在整个进程生命周期内
    跨请求复用。WechatService 每次请求都会新建 ConversationManager 实例，
    若缓存为实例级则每次都为空、内存多轮上下文形同虚设（只能依赖数据库回退）。
    类级缓存确保同一进程内的多轮对话命中内存，数据库作为重启后的持久化回退。
    """

    # 会话超时时间（秒）
    SESSION_TIMEOUT = 1800  # 30分钟

    # 类级共享的内存会话缓存 {session_id: SessionContext}
    _sessions: Dict[str, "SessionContext"] = {}

    # 不同意图所需的必要实体
    REQUIRED_ENTITIES = {
        "flight_search": ["departure_city", "arrival_city", "departure_date"],
        "hotel_search": ["arrival_city", "checkin_date", "checkout_date"],
        "train_search": ["departure_city", "arrival_city", "departure_date"],
        "ticket_search": ["arrival_city", "departure_date"],
        "cruise_search": ["departure_city", "departure_date"],
        "holiday_search": ["arrival_city", "departure_date"],
    }

    def __init__(self, db: Session):
        self.db = db

    def get_or_create_session(self, session_id: str, user_id: str) -> SessionContext:
        """获取或创建会话上下文"""
        # 机会式清理过期会话，避免类级缓存无限增长
        self._sweep_expired()

        # 检查内存缓存
        if session_id in self._sessions:
            session = self._sessions[session_id]
            # 检查是否超时
            if (datetime.now() - session.updated_at).total_seconds() < self.SESSION_TIMEOUT:
                logger.debug(f"从缓存获取会话: {session_id}")
                return session
            else:
                logger.info(f"会话超时，创建新会话: {session_id}")
                del self._sessions[session_id]

        # 尝试从数据库恢复
        session = self._load_from_db(session_id, user_id)
        if session:
            self._sessions[session_id] = session
            return session

        # 创建新会话
        logger.info(f"创建新会话: {session_id}")
        session = SessionContext(session_id, user_id)
        self._sessions[session_id] = session
        return session

    def _sweep_expired(self) -> None:
        """清除内存缓存中已超时的会话（O(n)，仅在缓存较大时才执行）。"""
        if len(self._sessions) < 100:
            return
        now = datetime.now()
        expired = [
            sid for sid, s in self._sessions.items()
            if (now - s.updated_at).total_seconds() >= self.SESSION_TIMEOUT
        ]
        for sid in expired:
            del self._sessions[sid]
        if expired:
            logger.info(f"清理过期会话 {len(expired)} 个，当前缓存 {len(self._sessions)} 个")

    def update_context(
        self,
        session_id: str,
        intent: Optional[str] = None,
        entities: Optional[Dict[str, Any]] = None,
    ):
        """更新会话上下文"""
        if session_id not in self._sessions:
            logger.warning(f"会话不存在: {session_id}")
            return

        session = self._sessions[session_id]
        session.update(intent=intent, entities=entities)
        logger.debug(f"更新会话 {session_id}: intent={intent}, entities={entities}")

    def get_context(self, session_id: str) -> Optional[SessionContext]:
        """获取会话上下文"""
        return self._sessions.get(session_id)

    def is_complete(self, session_id: str) -> bool:
        """
        判断对话是否收集完所需信息

        Returns:
            True: 信息完整，可以执行查询
            False: 信息不完整，需要继续收集
        """
        session = self._sessions.get(session_id)
        if not session or not session.intent:
            return False

        required = self.REQUIRED_ENTITIES.get(session.intent, [])
        if not required:
            # 无需额外信息的意图（如 help, booking_list）
            return True

        # 检查必要实体是否都已收集
        for key in required:
            if key not in session.entities or not session.entities[key]:
                logger.debug(f"会话 {session_id} 缺少必要实体: {key}")
                return False

        return True

    def get_missing_entities(self, session_id: str) -> List[str]:
        """获取缺失的必要实体列表"""
        session = self._sessions.get(session_id)
        if not session or not session.intent:
            return []

        required = self.REQUIRED_ENTITIES.get(session.intent, [])
        missing = []
        for key in required:
            if key not in session.entities or not session.entities[key]:
                missing.append(key)

        return missing

    def generate_clarification(self, session_id: str) -> Optional[str]:
        """生成澄清问题"""
        missing = self.get_missing_entities(session_id)
        if not missing:
            return None

        session = self._sessions.get(session_id)
        if not session:
            return None

        # 根据缺失的实体生成追问
        entity_prompts = {
            "departure_city": "请问您的出发城市是？",
            "arrival_city": "请问您的目的地城市是？",
            "departure_date": "请问出发日期是？（如：明天、6月25日）",
            "return_date": "请问返程日期是？",
            "checkin_date": "请问入住日期是？",
            "checkout_date": "请问退房日期是？",
            "passenger_count": "请问有几位乘客？",
            "room_count": "请问需要几间房？",
        }

        # 优先询问第一个缺失的实体
        first_missing = missing[0]
        question = entity_prompts.get(first_missing, f"请提供{first_missing}")

        # 如果缺失多个，列出其他所需信息
        if len(missing) > 1:
            question += f"\n（还需要：{', '.join(missing[1:])}）"

        return question

    def get_history(
        self,
        session_id: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """获取会话历史消息"""
        try:
            records = (
                self.db.query(ConversationHistory)
                .filter(ConversationHistory.session_id == session_id)
                .order_by(ConversationHistory.created_at.desc())
                .limit(limit)
                .all()
            )

            history = []
            for record in reversed(records):
                history.append({
                    "role": record.message_type,
                    "content": record.content,
                    "intent": record.intent,
                    "created_at": record.created_at.isoformat(),
                })

            return history

        except Exception as e:
            logger.error(f"查询会话历史失败: {str(e)}")
            return []

    def clear_session(self, session_id: str):
        """清除会话"""
        if session_id in self._sessions:
            del self._sessions[session_id]
            logger.info(f"清除会话: {session_id}")

    def _load_from_db(self, session_id: str, user_id: str) -> Optional[SessionContext]:
        """从数据库恢复会话上下文"""
        try:
            # 查询最近的对话记录
            recent_record = (
                self.db.query(ConversationHistory)
                .filter(
                    ConversationHistory.session_id == session_id,
                    ConversationHistory.user_id == user_id,
                )
                .order_by(ConversationHistory.created_at.desc())
                .first()
            )

            if not recent_record:
                return None

            # 检查是否超时
            if (datetime.now() - recent_record.created_at).total_seconds() >= self.SESSION_TIMEOUT:
                logger.debug(f"数据库中的会话已超时: {session_id}")
                return None

            # 重建上下文
            session = SessionContext(session_id, user_id)
            if recent_record.intent:
                session.intent = recent_record.intent
            if recent_record.entities:
                session.entities = json.loads(recent_record.entities)

            logger.info(f"从数据库恢复会话: {session_id}")
            return session

        except Exception as e:
            logger.error(f"从数据库恢复会话失败: {str(e)}")
            return None
