"""add app_id to test_suites

Revision ID: 20250104_add_test_suite_app_id
Revises: 20250103_add_test_plan_suites
Create Date: 2025-01-04

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250104_add_test_suite_app_id'
down_revision = '20250103_add_test_plan_suites'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('test_suite', sa.Column('app_id', sa.BigInteger(), nullable=True, comment='关联APP'))
    op.create_foreign_key('fk_test_suite_app_id', 'test_suite', 'app', ['app_id'], ['id'], ondelete='CASCADE')
    op.create_index('ix_test_suite_app_id', 'test_suite', ['app_id'])


def downgrade():
    op.drop_index('ix_test_suite_app_id', table_name='test_suite')
    op.drop_constraint('fk_test_suite_app_id', 'test_suite', type_='foreignkey')
    op.drop_column('test_suite', 'app_id')
