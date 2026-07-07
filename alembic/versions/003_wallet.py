"""添加钱包相关表

Revision ID: 003_wallet
Revises: 002_approval
Create Date: 2026-06-23

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import TIMESTAMP, func

# revision identifiers, used by Alembic.
revision = '003_wallet'
down_revision = '002_approval'
branch_labels = None
depends_on = None


def upgrade():
    # 创建测试钱包表
    op.create_table(
        'test_wallets',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.String(50), nullable=False, comment='微信用户ID'),
        sa.Column('balance', sa.Integer(), nullable=False, server_default='1000000', comment='余额（分），默认10000元'),
        sa.Column('currency', sa.String(10), server_default='CNY', comment='货币类型'),
        sa.Column('status', sa.Integer(), nullable=False, server_default='1', comment='状态：1-正常，0-冻结'),
        sa.Column('created_at', TIMESTAMP, server_default=func.now(), comment='创建时间'),
        sa.Column('updated_at', TIMESTAMP, server_default=func.now(), onupdate=func.now(), comment='更新时间'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )

    op.create_index('idx_wallet_user_id', 'test_wallets', ['user_id'])

    # 创建钱包交易记录表
    op.create_table(
        'wallet_transactions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.String(50), nullable=False, comment='微信用户ID'),
        sa.Column('transaction_type', sa.String(20), nullable=False, comment='交易类型：recharge/payment/refund'),
        sa.Column('amount', sa.Integer(), nullable=False, comment='金额（分），正数为收入，负数为支出'),
        sa.Column('balance_before', sa.Integer(), nullable=False, comment='交易前余额（分）'),
        sa.Column('balance_after', sa.Integer(), nullable=False, comment='交易后余额（分）'),
        sa.Column('booking_id', sa.Integer(), nullable=True, comment='关联的预订记录ID'),
        sa.Column('order_id', sa.String(100), nullable=True, comment='关联的途牛订单号'),
        sa.Column('description', sa.Text(), nullable=True, comment='交易描述'),
        sa.Column('created_at', TIMESTAMP, server_default=func.now(), comment='创建时间'),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )

    op.create_index('idx_transaction_user_id', 'wallet_transactions', ['user_id'])
    op.create_index('idx_transaction_booking_id', 'wallet_transactions', ['booking_id'])
    op.create_index('idx_transaction_created_at', 'wallet_transactions', ['created_at'])


def downgrade():
    op.drop_index('idx_transaction_created_at', 'wallet_transactions')
    op.drop_index('idx_transaction_booking_id', 'wallet_transactions')
    op.drop_index('idx_transaction_user_id', 'wallet_transactions')
    op.drop_table('wallet_transactions')

    op.drop_index('idx_wallet_user_id', 'test_wallets')
    op.drop_table('test_wallets')
