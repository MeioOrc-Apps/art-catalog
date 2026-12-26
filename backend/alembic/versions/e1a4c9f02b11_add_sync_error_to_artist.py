"""add sync_error to artist

Revision ID: e1a4c9f02b11
Revises: dbd8259be32e
Create Date: 2026-12-26 16:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e1a4c9f02b11'
down_revision: str | Sequence[str] | None = 'dbd8259be32e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('artists', sa.Column('sync_error', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('artists', 'sync_error')
