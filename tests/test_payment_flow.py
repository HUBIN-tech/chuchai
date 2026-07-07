"""
测试支付流程

测试场景:
1. 查询余额
2. 创建预订
3. 自动支付
4. 查询交易记录
"""
import sys
import os
from pathlib import Path

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent))

# 设置 UTF-8 输出编码（Windows 环境）
if os.name == 'nt':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# 加载环境变量
from dotenv import load_dotenv
load_dotenv()

from datetime import datetime
from database.session import SessionLocal
from database.models.user_account import UserAccount
from database.models.booking_record import BookingRecord
from services.wallet_service import WalletService
from services.payment_service import PaymentService
from core.security import get_encryption_service


def test_payment_flow():
    """测试完整支付流程"""
    db = SessionLocal()

    try:
        print("=" * 60)
        print("测试支付流程")
        print("=" * 60)

        # 测试用户
        user_id = "test_user_001"

        # 1. 初始化服务
        wallet_service = WalletService(db)
        payment_service = PaymentService(db)

        # 直接创建测试用户（绕过API验证）
        existing_user = db.query(UserAccount).filter_by(user_id=user_id).first()
        if not existing_user:
            encryption_service = get_encryption_service()
            test_user = UserAccount(
                user_id=user_id,
                meituan_enterprise_id="test_mt_ent",
                meituan_access_key_encrypted=encryption_service.encrypt("test_access_key"),
                meituan_secret_key_encrypted=encryption_service.encrypt("test_secret_key"),
                status=1,
            )
            db.add(test_user)
            db.commit()
            print(f"\n1. 测试用户: {user_id} (已创建)")
        else:
            print(f"\n1. 测试用户: {user_id} (已存在)")

        # 2. 查询初始余额
        initial_balance = wallet_service.get_balance(user_id)
        print(f"2. 初始余额: ¥{initial_balance/100:.2f} 元")

        # 3. 创建测试订单（直接创建，不通过美团服务）
        print("\n3. 创建测试订单...")
        booking_detail = {
            "departure_city": "深圳",
            "arrival_city": "北京",
            "departure_date": "2024-06-25",
            "passenger_count": 1,
        }

        order_id = f"TN{datetime.now().strftime('%Y%m%d%H%M%S')}"
        total_price = 58000  # 580元

        booking_record = BookingRecord(
            user_id=user_id,
            booking_type="flight",
            order_id=order_id,
            order_status="pending",
            booking_detail=str(booking_detail),
            total_price=total_price,
            payment_url="https://pay.meituan.com/mock",
            payment_status="unpaid",
        )
        db.add(booking_record)
        db.commit()
        db.refresh(booking_record)

        print(f"   订单号: {booking_record.order_id}")
        print(f"   金额: ¥{total_price/100:.2f} 元")
        print(f"   状态: {booking_record.payment_status}")

        # 4. 执行支付
        print("\n4. 执行支付...")
        payment_result = payment_service.process_booking_payment(
            user_id=user_id,
            booking_record=booking_record,
            auto_pay=True,
        )

        print(f"   支付结果: {'成功' if payment_result['paid'] else '失败'}")
        print(f"   消息: {payment_result['message']}")

        if payment_result['paid']:
            print(f"   交易ID: {payment_result['transaction_id']}")
            print(f"   支付后余额: ¥{payment_result['balance']/100:.2f}")

        # 5. 查询最终余额
        final_balance = wallet_service.get_balance(user_id)
        print(f"\n5. 最终余额: ¥{final_balance/100:.2f} 元")
        print(f"   扣款金额: ¥{(initial_balance - final_balance)/100:.2f} 元")

        # 6. 查询交易记录
        print("\n6. 交易记录:")
        transactions = wallet_service.get_transaction_history(user_id, limit=5)
        for t in transactions:
            print(f"   [{t.created_at.strftime('%Y-%m-%d %H:%M:%S')}] "
                  f"{t.transaction_type} ¥{abs(t.amount)/100:.2f} 元 "
                  f"(余额: ¥{t.balance_after/100:.2f})")

        # 7. 验证订单状态
        print("\n7. 验证订单状态...")
        db.refresh(booking_record)
        print(f"   订单状态: {booking_record.order_status}")
        print(f"   支付状态: {booking_record.payment_status}")

        print("\n" + "=" * 60)
        print("测试完成!")
        print("=" * 60)

    except Exception as e:
        print(f"\n错误: {str(e)}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


def test_insufficient_balance():
    """测试余额不足场景"""
    db = SessionLocal()

    try:
        print("\n" + "=" * 60)
        print("测试余额不足场景")
        print("=" * 60)

        user_id = "test_user_002"

        wallet_service = WalletService(db)
        payment_service = PaymentService(db)

        # 直接创建测试用户（绕过API验证）
        existing_user = db.query(UserAccount).filter_by(user_id=user_id).first()
        if not existing_user:
            encryption_service = get_encryption_service()
            test_user = UserAccount(
                user_id=user_id,
                meituan_enterprise_id="test_mt_ent_2",
                meituan_access_key_encrypted=encryption_service.encrypt("test_access_key"),
                meituan_secret_key_encrypted=encryption_service.encrypt("test_secret_key"),
                status=1,
            )
            db.add(test_user)
            db.commit()

        # 查询余额
        balance = wallet_service.get_balance(user_id)
        print(f"\n当前余额: ¥{balance/100:.2f} 元")

        # 创建超额订单
        order_id = f"TN{datetime.now().strftime('%Y%m%d%H%M%S')}"
        total_price = balance + 10000  # 超出余额100元

        booking_record = BookingRecord(
            user_id=user_id,
            booking_type="flight",
            order_id=order_id,
            order_status="pending",
            booking_detail="{}",
            total_price=total_price,
            payment_url="https://pay.meituan.com/mock",
            payment_status="unpaid",
        )
        db.add(booking_record)
        db.commit()
        db.refresh(booking_record)

        print(f"创建订单: {order_id}, 金额: ¥{total_price/100:.2f} 元")

        # 尝试支付
        print("\n尝试支付...")
        payment_result = payment_service.process_booking_payment(
            user_id=user_id,
            booking_record=booking_record,
            auto_pay=True,
        )

        print(f"支付结果: {'成功' if payment_result['paid'] else '失败'}")
        print(f"消息: {payment_result['message']}")

        print("\n" + "=" * 60)

    except Exception as e:
        print(f"\n错误: {str(e)}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


if __name__ == "__main__":
    # 测试正常支付流程
    test_payment_flow()

    # 测试余额不足
    test_insufficient_balance()
