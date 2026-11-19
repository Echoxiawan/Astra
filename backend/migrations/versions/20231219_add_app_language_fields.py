"""add app_language fields

添加 APP 语言字段：
1. execution 表添加 app_language 字段
2. step_action_cache 表添加 language 字段并更新唯一约束

Revision ID: 20231219_add_language
Revises: 
Create Date: 2024-12-19
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20231219_add_language'
down_revision = None  # 请根据实际情况修改为前一个迁移的 revision ID
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. 为 execution 表添加 app_language 字段
    op.add_column('execution', sa.Column('app_language', sa.String(20), nullable=True, comment='APP语言设置'))
    
    # 2. 为 step_action_cache 表添加 language 字段
    op.add_column('step_action_cache', sa.Column('language', sa.String(20), nullable=True, comment='APP语言'))
    
    # 3. 删除旧的唯一约束（如果存在）
    try:
        op.drop_constraint('uq_step_action_cache_device_step', 'step_action_cache', type_='unique')
    except:
        pass  # 约束可能不存在
    
    # 4. 删除旧的索引（如果存在）
    try:
        op.drop_index('ix_step_action_cache_device_step', table_name='step_action_cache')
    except:
        pass  # 索引可能不存在
    
    # 5. 创建新的唯一约束（包含语言维度）
    op.create_unique_constraint(
        'uq_step_action_cache_device_step_lang', 
        'step_action_cache', 
        ['device_id', 'test_step_id', 'language']
    )
    
    # 6. 创建新的复合索引（包含语言维度）
    op.create_index(
        'ix_step_action_cache_device_step_lang', 
        'step_action_cache', 
        ['device_id', 'test_step_id', 'language']
    )


def downgrade() -> None:
    # 1. 删除新的约束和索引
    op.drop_index('ix_step_action_cache_device_step_lang', table_name='step_action_cache')
    op.drop_constraint('uq_step_action_cache_device_step_lang', 'step_action_cache', type_='unique')
    
    # 2. 恢复旧的约束和索引
    op.create_unique_constraint(
        'uq_step_action_cache_device_step', 
        'step_action_cache', 
        ['device_id', 'test_step_id']
    )
    op.create_index(
        'ix_step_action_cache_device_step', 
        'step_action_cache', 
        ['device_id', 'test_step_id']
    )
    
    # 3. 删除 language 字段
    op.drop_column('step_action_cache', 'language')
    
    # 4. 删除 app_language 字段
    op.drop_column('execution', 'app_language')
