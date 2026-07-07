"""将途牛单一 API Key 凭据改造为美团三段式凭据（可选，按用户覆盖全局默认）

把 user_accounts 表的途牛凭据列替换为美团凭据列：
- 删除 tuniu_api_key_encrypted / tuniu_user_id
- 新增 meituan_enterprise_id / meituan_access_key_encrypted / meituan_secret_key_encrypted

美团凭据列均可空：留空表示该用户使用 .env 中的全局默认凭据
（MEITUAN_ENTERPRISE_ID / MEITUAN_ACCESS_KEY / MEITUAN_SECRET_KEY）。

Revision ID: 006_meituan_credentials
Revises: 005_prebook_approval
Create Date: 2026-07-01 10:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '006_meituan_credentials'
down_revision = '005_prebook_approval'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 新增美团凭据列（可空：留空即回退到 .env 全局凭据）
    op.add_column(
        'user_accounts',
        sa.Column('meituan_enterprise_id', sa.String(64), nullable=True,
                  comment='美团企业ID（留空则用全局默认）'),
    )
    op.add_column(
        'user_accounts',
        sa.Column('meituan_access_key_encrypted', sa.String(200), nullable=True,
                  comment='美团accessKey（AES-256加密，留空则用全局默认）'),
    )
    op.add_column(
        'user_accounts',
        sa.Column('meituan_secret_key_encrypted', sa.String(200), nullable=True,
                  comment='美团secretKey（AES-256加密，留空则用全局默认）'),
    )

    # 删除途牛凭据列
    op.drop_column('user_accounts', 'tuniu_api_key_encrypted')
    op.drop_column('user_accounts', 'tuniu_user_id')


def downgrade() -> None:
    op.add_column(
        'user_accounts',
        sa.Column('tuniu_user_id', sa.String(50), nullable=True, comment='途牛用户ID'),
    )
    op.add_column(
        'user_accounts',
        sa.Column('tuniu_api_key_encrypted', sa.String(200), nullable=False,
                  server_default='', comment='途牛API Key（AES-256加密）'),
    )

    op.drop_column('user_accounts', 'meituan_secret_key_encrypted')
    op.drop_column('user_accounts', 'meituan_access_key_encrypted')
    op.drop_column('user_accounts', 'meituan_enterprise_id')
