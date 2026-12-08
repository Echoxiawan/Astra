"""扩展 WebUI 平台支持（PlatformEnum 增加 web、浏览器槽位配置与 web_version_id）。

Revision ID: 20261208_web_platform_support
Revises: 20261118_imported_appium_scripts
"""
from alembic import op
import sqlalchemy as sa


revision = "20261208_web_platform_support"
down_revision = "20261118_imported_appium_scripts"
branch_labels = None
depends_on = None


def _table_columns(table_name: str):
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return None
    return {col["name"] for col in inspector.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. 扩展 device.platform 与 app_version.platform ENUM 加入 'web'
    if dialect == "mysql":
        if _table_columns("device") is not None:
            op.execute(
                "ALTER TABLE device MODIFY COLUMN platform ENUM('ios', 'android', 'web') NOT NULL"
            )
        if _table_columns("app_version") is not None:
            op.execute(
                "ALTER TABLE app_version MODIFY COLUMN platform ENUM('ios', 'android', 'web') NOT NULL COMMENT '平台'"
            )

    # 2. device.browser_config（存储 Web 浏览器执行槽位配置）
    device_cols = _table_columns("device")
    if device_cols is not None and "browser_config" not in device_cols:
        op.add_column(
            "device",
            sa.Column(
                "browser_config",
                sa.JSON(),
                nullable=True,
                comment="WebUI 浏览器槽位配置（内核、视口、UA、Mobile 模拟、ws_endpoint 等）",
            ),
        )

    # 3. execution.web_version_id
    exec_cols = _table_columns("execution")
    if exec_cols is not None and "web_version_id" not in exec_cols:
        op.add_column(
            "execution",
            sa.Column(
                "web_version_id",
                sa.BigInteger(),
                sa.ForeignKey("app_version.id"),
                nullable=True,
                comment="Web站点环境版本ID",
            ),
        )

    # 4. test_plan.web_version_id
    plan_cols = _table_columns("test_plan")
    if plan_cols is not None and "web_version_id" not in plan_cols:
        op.add_column(
            "test_plan",
            sa.Column(
                "web_version_id",
                sa.BigInteger(),
                sa.ForeignKey("app_version.id"),
                nullable=True,
                comment="Web站点环境版本",
            ),
        )


def downgrade():
    plan_cols = _table_columns("test_plan")
    if plan_cols is not None and "web_version_id" in plan_cols:
        op.drop_column("test_plan", "web_version_id")

    exec_cols = _table_columns("execution")
    if exec_cols is not None and "web_version_id" in exec_cols:
        op.drop_column("execution", "web_version_id")

    device_cols = _table_columns("device")
    if device_cols is not None and "browser_config" in device_cols:
        op.drop_column("device", "browser_config")

    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        if _table_columns("app_version") is not None:
            op.execute(
                "ALTER TABLE app_version MODIFY COLUMN platform ENUM('ios', 'android') NOT NULL COMMENT '平台'"
            )
        if _table_columns("device") is not None:
            op.execute(
                "ALTER TABLE device MODIFY COLUMN platform ENUM('ios', 'android') NOT NULL"
            )
