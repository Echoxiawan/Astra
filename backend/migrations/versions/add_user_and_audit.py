"""添加用户和操作日志表，TestPlan 添加 updated_by 字段

Revision ID: add_user_and_audit
Revises: 
Create Date: 2024-12-22

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'add_user_and_audit'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # 创建用户表
    op.create_table(
        'user',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('username', sa.String(100), nullable=False, unique=True, comment='用户名（LDAP uid）'),
        sa.Column('display_name', sa.String(100), nullable=True, comment='显示名称'),
        sa.Column('email', sa.String(255), nullable=True, comment='邮箱'),
        sa.Column('status', sa.Enum('active', 'disabled', name='userstatusenum'), default='active', comment='用户状态'),
        sa.Column('last_login_at', sa.DateTime(), nullable=True, comment='最后登录时间'),
        sa.Column('last_login_ip', sa.String(50), nullable=True, comment='最后登录IP'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_user_username', 'user', ['username'], unique=True)

    # 创建操作日志表
    op.create_table(
        'operation_log',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('username', sa.String(100), nullable=False, index=True, comment='操作者用户名'),
        sa.Column('operation_type', sa.Enum('create', 'update', 'delete', 'execute', 'login', 'logout', name='operationtypeenum'), nullable=False, comment='操作类型'),
        sa.Column('resource_type', sa.String(100), nullable=False, comment='资源类型'),
        sa.Column('resource_id', sa.BigInteger(), nullable=True, comment='资源ID'),
        sa.Column('resource_name', sa.String(255), nullable=True, comment='资源名称'),
        sa.Column('description', sa.Text(), nullable=True, comment='操作描述'),
        sa.Column('request_path', sa.String(500), nullable=True, comment='请求路径'),
        sa.Column('request_method', sa.String(10), nullable=True, comment='请求方法'),
        sa.Column('request_body', sa.JSON(), nullable=True, comment='请求体'),
        sa.Column('client_ip', sa.String(50), nullable=True, comment='客户端IP'),
        sa.Column('user_agent', sa.String(500), nullable=True, comment='User-Agent'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), index=True),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_operation_log_username', 'operation_log', ['username'])
    op.create_index('ix_operation_log_created_at', 'operation_log', ['created_at'])

    # 给 test_plan 表添加 updated_by 字段
    op.add_column('test_plan', sa.Column('updated_by', sa.String(100), nullable=True, comment='更新人'))


def downgrade():
    # 删除 test_plan 的 updated_by 字段
    op.drop_column('test_plan', 'updated_by')

    # 删除操作日志表
    op.drop_index('ix_operation_log_created_at', table_name='operation_log')
    op.drop_index('ix_operation_log_username', table_name='operation_log')
    op.drop_table('operation_log')

    # 删除用户表
    op.drop_index('ix_user_username', table_name='user')
    op.drop_table('user')
