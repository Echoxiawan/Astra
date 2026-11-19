"""add rerun_count to execution_device

Revision ID: 20250527_add_rerun_count
Revises: 20250527_add_device_lease_fields
"""
from alembic import op
import sqlalchemy as sa

revision = "20250527_add_rerun_count"
down_revision = "20250527_add_device_lease_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "execution_device",
        sa.Column("rerun_count", sa.Integer(), server_default="0", nullable=True,
                  comment="重跑次数，0表示原始执行"),
    )


def downgrade() -> None:
    op.drop_column("execution_device", "rerun_count")
