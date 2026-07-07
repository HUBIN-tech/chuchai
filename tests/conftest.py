"""
Test configuration

Provides:
- mock_db: SQLAlchemy Session mock (unit tests)
- db_session: in-memory SQLite session (integration tests)
- Common ORM fixtures
- Environment variable placeholders (ENCRYPTION_KEY, ANTHROPIC_API_KEY, etc.)
"""
import sys
import os
import json
import pytest
from datetime import datetime
from unittest.mock import MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

# ──────────────────────────────────────────────
# Stub out packages that are unavailable in the
# test environment (e.g. anthropic, dashscope)
# so that the import chain doesn't fail at
# collection time.
# ──────────────────────────────────────────────
_ANTHROPIC_STUB = MagicMock()
_ANTHROPIC_STUB.Anthropic = MagicMock
_ANTHROPIC_STUB.APIError = Exception
_ANTHROPIC_STUB.APIConnectionError = Exception
_ANTHROPIC_STUB.RateLimitError = Exception

sys.modules.setdefault("anthropic", _ANTHROPIC_STUB)
sys.modules.setdefault("dashscope", MagicMock())
sys.modules.setdefault("chromadb", MagicMock())
sys.modules.setdefault("langgraph", MagicMock())
sys.modules.setdefault("langchain", MagicMock())
sys.modules.setdefault("langchain_community", MagicMock())

# Test placeholder environment variables
os.environ.setdefault("ENCRYPTION_KEY", "dGVzdGtleXRlc3RrZXl0ZXN0a2V5dGVzdGtleXQ=")  # 32-byte base64
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-test-placeholder")
os.environ.setdefault("CC2WECHAT_BASE_URL", "http://localhost:9000")
os.environ.setdefault("CC2WECHAT_API_TOKEN", "test-token")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-token")

from database.base import Base
from database.models import (
    UserAccount,
    BookingRecord,
    ConversationHistory,
    ApprovalRecord,
    TestWallet,
    WalletTransaction,
)


# ──────────────────────────────────────────────
# 单元测试 fixtures（纯 Mock，不碰数据库）
# ──────────────────────────────────────────────

@pytest.fixture
def mock_db() -> MagicMock:
    """SQLAlchemy Session mock，供单元测试注入服务"""
    return MagicMock(spec=Session)


@pytest.fixture
def mock_cc2wechat() -> MagicMock:
    """cc2wechat 客户端 mock"""
    client = MagicMock()
    client.send_text.return_value = {"ok": True}
    return client


# ──────────────────────────────────────────────
# 集成测试 fixtures（内存 SQLite 真实数据库）
# ──────────────────────────────────────────────

@pytest.fixture(scope="session")
def in_memory_engine():
    """会话级内存 SQLite 引擎，所有表在启动时建好"""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(in_memory_engine):
    """函数级数据库 Session，每个测试后自动回滚"""
    connection = in_memory_engine.connect()
    transaction = connection.begin()
    TestingSession = sessionmaker(bind=connection)
    session = TestingSession()

    yield session

    session.close()
    transaction.rollback()
    connection.close()


# ─────────────────────��────────────────────────
# ORM 实例 fixtures
# ──────────────────────────────────────────────

@pytest.fixture
def sample_user_account() -> UserAccount:
    """未持久化的示例账户对象"""
    return UserAccount(
        user_id="test_user_001",
        meituan_enterprise_id="mt_ent_001",
        meituan_access_key_encrypted="ZW5jcnlwdGVkX2FrZXk=",  # base64 占位
        meituan_secret_key_encrypted="ZW5jcnlwdGVkX3NrZXk=",  # base64 占位
        status=1,
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )


@pytest.fixture
def sample_booking_record() -> BookingRecord:
    """未持久化的示例预订记录"""
    return BookingRecord(
        user_id="test_user_001",
        booking_type="flight",
        order_id="TN20260101120000",
        order_status="pending",
        payment_status="unpaid",
        booking_detail=json.dumps(
            {"departure_city": "深圳", "arrival_city": "北京", "departure_date": "2026-07-01"},
            ensure_ascii=False,
        ),
        total_price=58000,  # 580 元（分）
        payment_url="https://pay.meituan.com/mock",
        created_at=datetime(2026, 1, 1),
    )


@pytest.fixture
def sample_wallet(db_session) -> TestWallet:
    """已持久化的测试钱包（余额 10000 元）"""
    wallet = TestWallet(
        user_id="test_user_001",
        balance=1_000_000,  # 10000 元
        currency="CNY",
        status=1,
    )
    db_session.add(wallet)
    db_session.flush()
    return wallet


@pytest.fixture
def persisted_user(db_session, sample_user_account) -> UserAccount:
    """已持久化到内存 SQLite 的账户"""
    db_session.add(sample_user_account)
    db_session.flush()
    return sample_user_account


@pytest.fixture
def persisted_booking(db_session, sample_booking_record) -> BookingRecord:
    """已持久化到内存 SQLite 的预订记录"""
    db_session.add(sample_booking_record)
    db_session.flush()
    return sample_booking_record
