"""预订前审批相关字段

Revision ID: 005_prebook_approval
Revises: 004_traveler_profile
Create Date: 2026-07-02

新增：
- user_accounts.dingtalk_user_id：钉钉 userid，用于查询该用户在钉钉的审批单状态
- approval_records.external_instance_id：钉钉审批实例号，用于对账与去重
"""
from alembic import op
import sqlalchemy as sa


revision = '005_prebook_approval'
down_revision = '004_traveler_profile'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'user_accounts',
        sa.Column('dingtalk_user_id', sa.String(64), nullable=True, comment='钉钉userid'),
    )
    op.add_column(
        'approval_records',
        sa.Column('external_instance_id', sa.String(128), nullable=True, comment='钉钉审批实例号'),
    )


def downgrade():
    op.drop_column('approval_records', 'external_instance_id')
    op.drop_column('user_accounts', 'dingtalk_user_id')
