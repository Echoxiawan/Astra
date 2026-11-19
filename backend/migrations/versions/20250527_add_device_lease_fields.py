"""add device lease fields

Revision ID: 20250527_add_device_lease_fields
Revises: 5d714b514317
"""
from alembic import op
import sqlalchemy as sa

revision = "20250527_add_device_lease_fields"
down_revision = "5d714b514317"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "device",
        sa.Column("occupied_by", sa.String(length=100), nullable=True,
                  comment="占用者标识：NULL=空闲，internal=内部任务，其他=第三方 caller_id"),
    )
    op.add_column(
        "device",
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True,
                  comment="租约到期时间，超过此时间由定时任务自动释放"),
    )


def downgrade():
    op.drop_column("device", "lease_expires_at")
    op.drop_column("device", "occupied_by")
