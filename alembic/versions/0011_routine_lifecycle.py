"""Routine archive and soft-delete timestamps."""
from alembic import op
import sqlalchemy as sa

revision = '0011_routine_lifecycle'
down_revision = '0010_targets'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('routines', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('routines', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column('routines', 'deleted_at')
    op.drop_column('routines', 'archived_at')
