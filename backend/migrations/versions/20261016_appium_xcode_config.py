"""add per-Appium-server iOS Xcode signing configuration

Revision ID: 20261016_appium_xcode_config
Revises: 20260826_execution_skipped
"""
from alembic import context, op
import sqlalchemy as sa


revision = "20261016_appium_xcode_config"
down_revision = "20260826_execution_skipped"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(
        column["name"] == column_name
        for column in inspector.get_columns(table_name)
    )


def upgrade():
    if context.is_offline_mode() or not _column_exists("appium_server", "xcode_org_id"):
        op.add_column(
            "appium_server",
            sa.Column(
                "xcode_org_id",
                sa.String(length=100),
                nullable=True,
                comment="Apple Developer Team ID；为空时回退全局配置",
            ),
        )
    if context.is_offline_mode() or not _column_exists("appium_server", "xcode_signing_id"):
        op.add_column(
            "appium_server",
            sa.Column(
                "xcode_signing_id",
                sa.String(length=255),
                nullable=True,
                comment="Xcode 签名身份；为空时回退全局配置",
            ),
        )
    if context.is_offline_mode() or not _column_exists("appium_server", "keychain_password_encrypted"):
        op.add_column(
            "appium_server",
            sa.Column(
                "keychain_password_encrypted",
                sa.Text(),
                nullable=True,
                comment="Mac Keychain 密码密文，不向 API 返回明文",
            ),
        )


def downgrade():
    if context.is_offline_mode() or _column_exists("appium_server", "keychain_password_encrypted"):
        op.drop_column("appium_server", "keychain_password_encrypted")
    if context.is_offline_mode() or _column_exists("appium_server", "xcode_signing_id"):
        op.drop_column("appium_server", "xcode_signing_id")
    if context.is_offline_mode() or _column_exists("appium_server", "xcode_org_id"):
        op.drop_column("appium_server", "xcode_org_id")
