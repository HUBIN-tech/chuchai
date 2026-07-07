"""创建用户账户、预订记录和对话历史表

Revision ID: 001_init
Revises:
Create Date: 2026-06-19 14:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '001_init'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 创建用户账户表
    op.create_table(
        'user_accounts',
        sa.Column('user_id', sa.String(50), nullable=False, comment='微信用户标识'),
        sa.Column('tuniu_api_key_encrypted', sa.String(200), nullable=False, comment='途牛API Key（AES-256加密）'),
        sa.Column('tuniu_user_id', sa.String(50), nullable=True, comment='途牛用户ID'),
        sa.Column('claude_config', sa.Text(), nullable=True, comment='Claude配置JSON'),
        sa.Column('status', sa.Integer(), nullable=False, server_default='1', comment='状态：1-启用，0-禁用，-1-已删除'),
        sa.Column('preferences', sa.Text(), nullable=True, comment='用户偏好JSON'),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False, comment='创建时间'),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP'), nullable=False, comment='更新时间'),
        sa.Column('last_active_at', sa.TIMESTAMP(), nullable=True, comment='最后活跃时间'),
        sa.PrimaryKeyConstraint('user_id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )
    op.create_index('idx_status', 'user_accounts', ['status'])
    op.create_index('idx_last_active', 'user_accounts', ['last_active_at'])

    # 创建预订记录表
    op.create_table(
        'booking_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.String(50), nullable=False, comment='微信用户ID'),
        sa.Column('booking_type', sa.String(20), nullable=False, comment='类型：flight/hotel/train/ticket'),
        sa.Column('order_id', sa.String(100), nullable=True, comment='途牛订单号'),
        sa.Column('order_status', sa.String(20), nullable=False, server_default='pending', comment='订单状态'),
        sa.Column('booking_detail', sa.Text(), nullable=False, comment='预订详情JSON'),
        sa.Column('total_price', sa.Integer(), nullable=True, comment='总价（分）'),
        sa.Column('currency', sa.String(10), nullable=True, server_default='CNY', comment='货币类型'),
        sa.Column('payment_url', sa.String(500), nullable=True, comment='支付链接'),
        sa.Column('payment_status', sa.String(20), nullable=True, server_default='unpaid', comment='支付状态'),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP'), comment='创建时间'),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP'), comment='更新时间'),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )
    op.create_index('idx_user_id', 'booking_records', ['user_id'])
    op.create_index('idx_order_id', 'booking_records', ['order_id'])
    op.create_index('idx_created_at', 'booking_records', ['created_at'])
    op.create_index('idx_booking_type', 'booking_records', ['booking_type'])

    # 创建对话历史表
    op.create_table(
        'conversation_history',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.String(50), nullable=False, comment='微信用户ID'),
        sa.Column('session_id', sa.String(100), nullable=False, comment='会话ID'),
        sa.Column('message_type', sa.String(20), nullable=False, comment='消息类型：user/assistant/system'),
        sa.Column('content', sa.Text(), nullable=False, comment='消息内容'),
        sa.Column('intent', sa.String(50), nullable=True, comment='识别的意图'),
        sa.Column('entities', sa.Text(), nullable=True, comment='提取的实体JSON'),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP'), comment='创建时间'),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )
    op.create_index('idx_user_session', 'conversation_history', ['user_id', 'session_id'])
    op.create_index('idx_created_at', 'conversation_history', ['created_at'])


def downgrade() -> None:
    op.drop_table('conversation_history')
    op.drop_table('booking_records')
    op.drop_table('user_accounts')
