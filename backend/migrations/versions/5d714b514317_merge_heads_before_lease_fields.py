"""merge heads before lease fields

Revision ID: 5d714b514317
Revises: 20231219_add_language, 20250104_add_rerun_columns
"""
from typing import Sequence, Union

revision: str = "5d714b514317"
down_revision: Union[str, Sequence[str], None] = (
    "20231219_add_language",
    "20250104_add_rerun_columns",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
