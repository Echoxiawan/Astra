"""新增执行时测试用例描述快照。

Revision ID: 20260821_case_desc_snapshot
Revises: 20260818_script_execution
"""
from alembic import context, op
import sqlalchemy as sa


revision = "20260821_case_desc_snapshot"
down_revision = "20260818_script_execution"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    """在线迁移时读取真实表结构，兼容 MySQL 非事务 DDL 的部分完成状态。"""
    inspector = sa.inspect(op.get_bind())
    return any(
        column["name"] == column_name
        for column in inspector.get_columns(table_name)
    )


def upgrade():
    # 离线模式无法检查数据库结构，需要继续生成完整 SQL；在线模式则保证重复执行安全。
    if context.is_offline_mode() or not _column_exists(
        "execution", "test_case_description_snapshot"
    ):
        op.add_column(
            "execution",
            sa.Column(
                "test_case_description_snapshot",
                sa.Text(),
                nullable=True,
                comment="执行时测试用例描述快照",
            ),
        )


def downgrade():
    if context.is_offline_mode() or _column_exists(
        "execution", "test_case_description_snapshot"
    ):
        op.drop_column("execution", "test_case_description_snapshot")
