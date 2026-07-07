"""创建审批申报记录表

Revision ID: 002_approval
Revises: 001_init
Create Date: 2026-06-21 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '002_approval'
down_revision = '001_init'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'approval_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.String(50), nullable=False, comment='申请人微信用户ID'),
        sa.Column('applicant_name', sa.String(50), nullable=False, comment='申请人姓名'),
        sa.Column('trip_type', sa.String(20), nullable=False, server_default='business', comment='出差类型'),
        sa.Column('destination', sa.String(100), nullable=False, comment='目的地'),
        sa.Column('start_date', sa.String(20), nullable=False, comment='开始日期'),
        sa.Column('end_date', sa.String(20), nullable=False, comment='结束日期'),
        sa.Column('estimated_cost', sa.Integer(), nullable=True, comment='预估费用(分)'),
        sa.Column('reason', sa.Text(), nullable=False, comment='出差事由'),
        sa.Column('approver', sa.String(50), nullable=True, comment='审批人'),
        sa.Column('approval_status', sa.String(20), nullable=False, server_default='pending', comment='审批状态'),
        sa.Column('approval_comment', sa.Text(), nullable=True, comment='审批意见'),
        sa.Column('approved_at', sa.TIMESTAMP(), nullable=True, comment='审批时间'),
        sa.Column('related_bookings', sa.Text(), nullable=True, comment='关联订单JSON'),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False, comment='创建时间'),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=sa.text('CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP'), nullable=False, comment='更新时间'),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4'
    )
    op.create_index('idx_approval_user_id', 'approval_records', ['user_id'])
    op.create_index('idx_approval_status', 'approval_records', ['approval_status'])
    op.create_index('idx_approval_created_at', 'approval_records', ['created_at'])


def downgrade() -> None:
    op.drop_table('approval_records')
