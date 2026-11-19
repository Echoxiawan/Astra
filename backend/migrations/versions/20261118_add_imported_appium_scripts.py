"""用例支持用户导入外部脚本。

Revision ID: 20261118_imported_appium_scripts
Revises: 20261118_draft_postconditions
"""
from alembic import op
import sqlalchemy as sa


revision = "20261118_imported_appium_scripts"
down_revision = "20261118_draft_postconditions"
branch_labels = None
depends_on = None


def _columns():
    inspector = sa.inspect(op.get_bind())
    if "test_case" not in inspector.get_table_names():
        return None
    return {column["name"] for column in inspector.get_columns("test_case")}


def upgrade():
    columns = _columns()
    if columns is None or "imported_appium_scripts" in columns:
        return
    op.add_column(
        "test_case",
        sa.Column(
            "imported_appium_scripts",
            sa.JSON(),
            nullable=True,
            comment="按平台保存的导入脚本 OSS 元数据",
        ),
    )


def downgrade():
    columns = _columns()
    if columns is None or "imported_appium_scripts" not in columns:
        return
    op.drop_column("test_case", "imported_appium_scripts")
