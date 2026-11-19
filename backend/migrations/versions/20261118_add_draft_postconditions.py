"""草稿用例新增后置条件字段。

Revision ID: 20261118_draft_postconditions
Revises: 20261016_appium_xcode_config
"""
from alembic import op
import sqlalchemy as sa


revision = "20261118_draft_postconditions"
down_revision = "20261016_appium_xcode_config"
branch_labels = None
depends_on = None


def _draft_columns():
    """草稿表由应用启动时的 create_all 创建，迁移需兼容表/列尚未存在的场景。"""
    inspector = sa.inspect(op.get_bind())
    if "draft_test_case" not in inspector.get_table_names():
        return None
    return {column["name"] for column in inspector.get_columns("draft_test_case")}


def upgrade():
    columns = _draft_columns()
    if columns is None or "postconditions" in columns:
        return
    op.add_column(
        "draft_test_case",
        sa.Column("postconditions", sa.Text(), nullable=True, comment="后置条件"),
    )


def downgrade():
    columns = _draft_columns()
    if columns is None or "postconditions" not in columns:
        return
    op.drop_column("draft_test_case", "postconditions")
