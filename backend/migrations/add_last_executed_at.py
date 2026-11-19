"""添加 last_executed_at 字段防止重复执行

Revision ID: add_last_executed_at
Revises: add_schedule_enabled_index
Create Date: 2026-01-06

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import DateTime


# revision identifiers
revision = 'add_last_executed_at'
down_revision = 'add_schedule_enabled_index'
branch_labels = None
depends_on = None


def upgrade():
    # 添加 last_executed_at 字段
    op.add_column(
        'test_plan',
        sa.Column('last_executed_at', DateTime, nullable=True, comment='上次定时执行时间，用于防止重复执行')
    )


def downgrade():
    # 删除 last_executed_at 字段
    op.drop_column('test_plan', 'last_executed_at')
