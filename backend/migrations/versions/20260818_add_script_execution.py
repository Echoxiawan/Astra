"""新增独立测试脚本执行模式与结果表。

Revision ID: 20260818_script_execution
Revises: 20260810_appium_script
"""
from alembic import op
import sqlalchemy as sa


revision = "20260818_script_execution"
down_revision = "20260810_appium_script"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "execution",
        sa.Column("execution_mode", sa.String(length=20), server_default="ai", nullable=False, comment="执行方式：ai/script"),
    )
    op.add_column(
        "test_plan_execution",
        sa.Column("execution_mode", sa.String(length=20), server_default="ai", nullable=False, comment="执行方式：ai/script"),
    )
    op.create_table(
        "script_execution_result",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("execution_device_id", sa.BigInteger(), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("script_key", sa.String(length=500), nullable=False),
        sa.Column("script_source_execution_id", sa.BigInteger(), nullable=False),
        sa.Column("script_format_version", sa.Integer(), nullable=False),
        sa.Column("script_sha256", sa.String(length=64), nullable=True),
        sa.Column("runtime_overrides", sa.JSON(), nullable=True),
        sa.Column("pytest_exit_code", sa.Integer(), nullable=True),
        sa.Column("stdout", sa.Text(), nullable=True),
        sa.Column("stderr", sa.Text(), nullable=True),
        sa.Column("output_truncated", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("process_pid", sa.Integer(), nullable=True),
        sa.Column("process_group_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
        sa.ForeignKeyConstraint(["execution_device_id"], ["execution_device.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_device_id", name="uq_script_execution_result_device"),
    )
    op.create_index("ix_script_execution_result_execution_device_id", "script_execution_result", ["execution_device_id"], unique=True)


def downgrade():
    op.drop_index("ix_script_execution_result_execution_device_id", table_name="script_execution_result")
    op.drop_table("script_execution_result")
    op.drop_column("test_plan_execution", "execution_mode")
    op.drop_column("execution", "execution_mode")
