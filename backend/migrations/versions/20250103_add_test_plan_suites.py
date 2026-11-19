"""add test plan suites relation

Revision ID: 20250103_add_test_plan_suites
Revises: 20241222_precondition
Create Date: 2025-01-03

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '20250103_add_test_plan_suites'
down_revision = '20241222_precondition'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'test_plan_suite',
        sa.Column('test_plan_id', sa.BigInteger(), nullable=False),
        sa.Column('test_suite_id', sa.BigInteger(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('test_plan_id', 'test_suite_id'),
        sa.ForeignKeyConstraint(['test_plan_id'], ['test_plan.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['test_suite_id'], ['test_suite.id'], ondelete='CASCADE')
    )


def downgrade():
    op.drop_table('test_plan_suite')
