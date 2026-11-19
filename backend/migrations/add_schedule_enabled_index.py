"""添加 schedule_enabled 索引

Revision ID: add_schedule_enabled_index
Revises: 
Create Date: 2026-01-06

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = 'add_schedule_enabled_index'
down_revision = None  # 根据你的实际情况修改
branch_labels = None
depends_on = None


def upgrade():
    # 添加 schedule_enabled 索引
    op.create_index(
        'ix_test_plan_schedule_enabled',
        'test_plan',
        ['schedule_enabled'],
        unique=False
    )


def downgrade():
    # 删除 schedule_enabled 索引
    op.drop_index('ix_test_plan_schedule_enabled', table_name='test_plan')
