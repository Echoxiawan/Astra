"""add rerun columns to execution and rerun_batches table

Revision ID: 20250104_add_rerun_columns
Revises: 20250104_add_test_suite_app_id
Create Date: 2025-01-04
"""
from alembic import op
import sqlalchemy as sa

revision = "20250104_add_rerun_columns"
down_revision = "20250104_add_test_suite_app_id"


def upgrade():
    op.add_column("execution", sa.Column("rerun_mode", sa.String(length=10), nullable=True, comment="single|batch|NULL(原始执行)"))
    op.add_column("execution", sa.Column("source_execution_id", sa.BigInteger(), nullable=True))
    op.add_column("execution", sa.Column("source_execution_device_id", sa.BigInteger(), nullable=True))
    op.add_column("execution", sa.Column("rerun_batch_id", sa.CHAR(length=36), nullable=True))
    op.add_column("execution", sa.Column("triggered_by", sa.String(length=100), nullable=True))
    op.create_foreign_key("fk_execution_source_exec", "execution", "execution", ["source_execution_id"], ["id"])
    op.create_foreign_key("fk_execution_source_exec_device", "execution", "execution_device", ["source_execution_device_id"], ["id"])
    op.create_index("idx_execution_rerun_batch_id", "execution", ["rerun_batch_id"])
    op.create_index("idx_execution_source_ed", "execution", ["source_execution_device_id"])
    op.create_index("idx_execution_plan_exec_status", "execution", ["plan_execution_id", "status"])
    op.create_table(
        "rerun_batches",
        sa.Column("id", sa.CHAR(length=36), primary_key=True),
        sa.Column("plan_execution_id", sa.BigInteger(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("requested_count", sa.Integer(), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("triggered_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=True, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("idx_rerun_batches_plan_exec", "rerun_batches", ["plan_execution_id"])
    op.create_index("idx_rerun_batches_triggered_by_created_at", "rerun_batches", ["triggered_by", "created_at"])
    op.create_foreign_key("fk_rerun_batches_plan_exec", "rerun_batches", "test_plan_execution", ["plan_execution_id"], ["id"])


def downgrade():
    op.drop_constraint("fk_rerun_batches_plan_exec", "rerun_batches", type_="foreignkey")
    op.drop_index("idx_rerun_batches_triggered_by_created_at", table_name="rerun_batches")
    op.drop_index("idx_rerun_batches_plan_exec", table_name="rerun_batches")
    op.drop_table("rerun_batches")
    op.drop_index("idx_execution_plan_exec_status", table_name="execution")
    op.drop_index("idx_execution_source_ed", table_name="execution")
    op.drop_index("idx_execution_rerun_batch_id", table_name="execution")
    op.drop_constraint("fk_execution_source_exec_device", "execution", type_="foreignkey")
    op.drop_constraint("fk_execution_source_exec", "execution", type_="foreignkey")
    op.drop_column("execution", "triggered_by")
    op.drop_column("execution", "rerun_batch_id")
    op.drop_column("execution", "source_execution_device_id")
    op.drop_column("execution", "source_execution_id")
    op.drop_column("execution", "rerun_mode")
