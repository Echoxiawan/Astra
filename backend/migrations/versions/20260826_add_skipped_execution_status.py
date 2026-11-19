"""新增执行级 skipped 状态。

Revision ID: 20260826_execution_skipped
Revises: 20260821_case_desc_snapshot
"""
from alembic import op
import sqlalchemy as sa


revision = "20260826_execution_skipped"
down_revision = "20260821_case_desc_snapshot"
branch_labels = None
depends_on = None


OLD_VALUES = (
    "pending", "running", "success", "failed",
    "partial_success", "cancelled",
)
NEW_VALUES = (*OLD_VALUES[:-1], "skipped", OLD_VALUES[-1])


def upgrade():
    for table_name in ("execution", "execution_device"):
        op.alter_column(
            table_name,
            "status",
            existing_type=sa.Enum(*OLD_VALUES, name="executionstatusenum"),
            type_=sa.Enum(*NEW_VALUES, name="executionstatusenum"),
            existing_nullable=False,
            existing_server_default="pending",
        )


def downgrade():
    # 收窄 ENUM 前先消除新值，避免 MySQL 在严格模式下拒绝 ALTER。
    for table_name in ("execution", "execution_device"):
        op.execute(
            sa.text(f"UPDATE {table_name} SET status = 'failed' WHERE status = 'skipped'")
        )
    for table_name in ("execution", "execution_device"):
        op.alter_column(
            table_name,
            "status",
            existing_type=sa.Enum(*NEW_VALUES, name="executionstatusenum"),
            type_=sa.Enum(*OLD_VALUES, name="executionstatusenum"),
            existing_nullable=False,
            existing_server_default="pending",
        )
