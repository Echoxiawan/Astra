"""add app precondition config

Revision ID: 20241222_precondition
Revises: 
Create Date: 2024-12-22 19:30:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision = '20241222_precondition'
down_revision = 'add_user_and_audit'  # 上一个迁移版本
branch_labels = None
depends_on = None


def upgrade():
    # 1. 为 app 表添加 precondition_config 字段
    op.add_column('app', sa.Column(
        'precondition_config',
        sa.JSON(),
        nullable=True,
        comment='APP级前置条件配置'
    ))
    
    # 2. 创建 app_precondition_cache 表
    op.create_table(
        'app_precondition_cache',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('app_id', sa.BigInteger(), nullable=False, comment='APP ID'),
        sa.Column('platform', sa.String(20), nullable=False, comment='平台: android/ios'),
        sa.Column('device_id', sa.BigInteger(), nullable=False, comment='设备ID'),
        sa.Column('step_text', sa.String(500), nullable=False, comment='步骤自然语言描述'),
        sa.Column('action_data', sa.JSON(), nullable=False, comment='AI返回的操作指令JSON'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), comment='创建时间'),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now(), comment='更新时间'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['app_id'], ['app.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['device_id'], ['device.id'], ondelete='CASCADE'),
    )
    
    # 3. 创建索引
    op.create_index('ix_app_precondition_cache_app_id', 'app_precondition_cache', ['app_id'])
    op.create_index('ix_app_precondition_cache_device_id', 'app_precondition_cache', ['device_id'])
    op.create_index('ix_app_precondition_cache_lookup', 'app_precondition_cache', ['app_id', 'platform', 'device_id'])
    
    # 4. 创建唯一约束
    op.create_unique_constraint(
        'uq_app_precondition_cache', 
        'app_precondition_cache', 
        ['app_id', 'platform', 'device_id', 'step_text']
    )


def downgrade():
    # 1. 删除 app_precondition_cache 表
    op.drop_table('app_precondition_cache')
    
    # 2. 删除 app.precondition_config 字段
    op.drop_column('app', 'precondition_config')
