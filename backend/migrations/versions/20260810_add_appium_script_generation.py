"""新增成功执行生成 Appium 脚本所需字段。

Revision ID: 20260810_appium_script
Revises: 20250527_add_rerun_count
"""
from alembic import op
import sqlalchemy as sa


revision = "20260810_appium_script"
down_revision = "20250527_add_rerun_count"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("execution", sa.Column("is_debug_mode", sa.Boolean(), server_default="0", nullable=False, comment="是否为调试执行"))
    op.add_column("execution_device", sa.Column("action_trace", sa.JSON(), nullable=True, comment="本次执行实际调用的结构化 Appium 动作"))
    op.add_column("test_case", sa.Column("system_preconditions", sa.JSON(), nullable=True, comment="最近一次成功执行时按平台记录的实际系统前置条件"))
    op.add_column("test_case", sa.Column("appium_scripts", sa.JSON(), nullable=True, comment="按平台保存的 Appium 脚本 OSS 元数据"))


def downgrade():
    op.drop_column("test_case", "appium_scripts")
    op.drop_column("test_case", "system_preconditions")
    op.drop_column("execution_device", "action_trace")
    op.drop_column("execution", "is_debug_mode")
