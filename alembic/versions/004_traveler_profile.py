"""添加 user_accounts.traveler_profile_encrypted 字段

Revision ID: 004_traveler_profile
Revises: 003_wallet
Create Date: 2026-06-24

用于存储用户的默认乘客信息（姓名/手机/证件号），AES-256 加密的 JSON。
下单时自动填充 tourists/contact 字段，避免每次都向用户索取。
"""
from alembic import op
import sqlalchemy as sa


revision = '004_traveler_profile'
down_revision = '003_wallet'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'user_accounts',
        sa.Column(
            'traveler_profile_encrypted',
            sa.Text(),
            nullable=True,
            comment='加密的默认乘客信息JSON'
        ),
    )


def downgrade():
    op.drop_column('user_accounts', 'traveler_profile_encrypted')
