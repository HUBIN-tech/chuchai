"""预订前审批编排测试

用内存 SQLite + 假网关/发起器/微信客户端，覆盖：
- start_approval：挂待审批、落审批记录、回写实例号、不扣费
- 同步「通过」：扣预存余额、订单转已支付、审批置通过、推送通知
- 同步「通过但余额不足」：不扣费、订单保持待审批
- 同步「驳回」：订单取消、审批置驳回
- 同步「待批」：不改动
- 网关未启用：安全跳过
"""
import json

import pytest

from database.models.approval_record import ApprovalRecord
from database.models.booking_record import BookingRecord
from database.models.user_account import UserAccount
from database.models.wallet import TestWallet
from services.dingtalk_approval_gateway import APPROVED, PENDING, REJECTED
from services.prebook_approval_service import PrebookApprovalService


# ==================== 测试替身 ====================

class FakeGateway:
    def __init__(self, status=PENDING, enabled=True):
        self._status = status
        self.enabled = enabled

    def query_user_approvals(self, dingtalk_user_id, biz_types=None, window_days=None):
        return {"success": True, "result": {"list": [{"status": self._status}]}}

    def evaluate(self, structured, instance_id=None):
        return self._status


class FakeInitiator:
    enabled = True

    def __init__(self, instance_id="DT-INST-1"):
        self.instance_id = instance_id
        self.calls = []

    def initiate(self, dingtalk_user_id, booking_record, reason):
        self.calls.append((dingtalk_user_id, booking_record.id, reason))
        return {"submitted": True, "instance_id": self.instance_id, "reason": None}


class FakeCC2:
    def __init__(self):
        self.sent = []

    def send_text(self, user_id, text):
        self.sent.append((user_id, text))
        return {"ok": True}


# ==================== fixtures ====================

USER = "test_user_001"
DT_UID = "ding_user_888"


@pytest.fixture
def account(db_session):
    acc = UserAccount(
        user_id=USER,
        meituan_enterprise_id="mt_ent",
        meituan_access_key_encrypted="ZW5jcnlwdGVkX2FrZXk=",
        meituan_secret_key_encrypted="ZW5jcnlwdGVkX3NrZXk=",
        dingtalk_user_id=DT_UID,
        status=1,
    )
    db_session.add(acc)
    db_session.flush()
    return acc


@pytest.fixture
def wallet(db_session):
    w = TestWallet(user_id=USER, balance=100_000, currency="CNY", status=1)  # 1000 元
    db_session.add(w)
    db_session.flush()
    return w


@pytest.fixture
def booking(db_session):
    b = BookingRecord(
        user_id=USER,
        booking_type="flight",
        order_id="TN-TEST-1",
        order_status="pending",
        payment_status="unpaid",
        booking_detail=json.dumps(
            {"params": {"arrival_city": "北京", "departure_date": "2026-07-10", "return_date": "2026-07-12"}},
            ensure_ascii=False,
        ),
        total_price=58_000,  # 580 元
    )
    db_session.add(b)
    db_session.flush()
    return b


def _service(db, status=PENDING, gateway_enabled=True, initiator=None, cc2=None):
    return PrebookApprovalService(
        db,
        gateway=FakeGateway(status=status, enabled=gateway_enabled),
        initiator=initiator or FakeInitiator(),
        cc2wechat=cc2 or FakeCC2(),
    )


# ==================== start_approval ====================

def test_start_approval_marks_pending_and_records_instance(db_session, account, booking):
    initiator = FakeInitiator(instance_id="DT-9")
    svc = _service(db_session, initiator=initiator)

    record = svc.start_approval(USER, booking, applicant_name="张三")

    assert booking.order_status == "pending_approval"
    assert booking.payment_status == "unpaid"  # 未扣费
    assert record.approval_status == "pending"
    assert record.external_instance_id == "DT-9"
    assert json.loads(record.related_bookings) == [booking.id]
    assert initiator.calls and initiator.calls[0][0] == DT_UID


# ==================== sync：通过 ====================

def test_sync_approved_deducts_and_confirms(db_session, account, wallet, booking):
    svc0 = _service(db_session)
    record = svc0.start_approval(USER, booking)

    cc2 = FakeCC2()
    svc = _service(db_session, status=APPROVED, cc2=cc2)
    out = svc.sync_pending_for_user(USER)

    assert out and out[0]["status"] == APPROVED
    db_session.refresh(record)
    db_session.refresh(booking)
    db_session.refresh(wallet)
    assert record.approval_status == "approved"
    assert booking.payment_status == "paid"
    assert booking.order_status == "confirmed"
    assert wallet.balance == 100_000 - 58_000  # 已扣款
    assert any("审批已通过" in t for _, t in cc2.sent)


def test_sync_approved_insufficient_balance_keeps_pending(db_session, account, booking):
    # 只有 100 元，订单 580 元
    db_session.add(TestWallet(user_id=USER, balance=10_000, currency="CNY", status=1))
    db_session.flush()

    svc0 = _service(db_session)
    record = svc0.start_approval(USER, booking)

    cc2 = FakeCC2()
    svc = _service(db_session, status=APPROVED, cc2=cc2)
    svc.sync_pending_for_user(USER)

    db_session.refresh(record)
    db_session.refresh(booking)
    assert record.approval_status == "approved"      # 审批仍标记通过
    assert booking.payment_status == "unpaid"         # 但未扣费
    assert booking.order_status == "pending_approval"
    assert any("余额不足" in t for _, t in cc2.sent)


# ==================== sync：驳回 ====================

def test_sync_rejected_cancels_order(db_session, account, wallet, booking):
    svc0 = _service(db_session)
    record = svc0.start_approval(USER, booking)

    cc2 = FakeCC2()
    svc = _service(db_session, status=REJECTED, cc2=cc2)
    svc.sync_pending_for_user(USER)

    db_session.refresh(record)
    db_session.refresh(booking)
    assert record.approval_status == "rejected"
    assert booking.order_status == "cancelled"
    assert booking.payment_status == "unpaid"
    assert wallet.balance == 100_000  # 未扣款
    assert any("未通过" in t for _, t in cc2.sent)


# ==================== sync：待批 / 网关关闭 ====================

def test_sync_pending_no_change(db_session, account, wallet, booking):
    svc0 = _service(db_session)
    record = svc0.start_approval(USER, booking)

    svc = _service(db_session, status=PENDING)
    out = svc.sync_pending_for_user(USER)

    assert out[0]["status"] == PENDING
    db_session.refresh(record)
    db_session.refresh(booking)
    assert record.approval_status == "pending"
    assert booking.order_status == "pending_approval"
    assert wallet.balance == 100_000


def test_sync_gateway_disabled_is_safe(db_session, account, booking):
    svc0 = _service(db_session)
    svc0.start_approval(USER, booking)

    svc = _service(db_session, gateway_enabled=False)
    out = svc.sync_pending_for_user(USER)
    assert out[0]["status"] == PENDING
    assert out[0]["reason"] == "gateway_disabled"


def test_sync_no_dingtalk_uid_is_safe(db_session, wallet, booking):
    # 账户存在但未设 dingtalk_user_id
    db_session.add(UserAccount(user_id=USER, meituan_enterprise_id="mt_ent", meituan_access_key_encrypted="eA==", meituan_secret_key_encrypted="eA==", status=1))
    db_session.flush()

    svc0 = _service(db_session)
    svc0.start_approval(USER, booking)

    svc = _service(db_session, status=APPROVED)
    out = svc.sync_pending_for_user(USER)
    assert out[0]["status"] == PENDING
    assert out[0]["reason"] == "no_dingtalk_user_id"
    db_session.refresh(booking)
    assert booking.payment_status == "unpaid"  # 无 uid 不会误扣
