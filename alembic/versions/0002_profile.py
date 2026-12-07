"""Add profile defaults and session devices."""
from alembic import op
import sqlalchemy as sa

revision = '0002_profile'
down_revision = '0001_identity'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('members', sa.Column('timezone', sa.String(64), nullable=False, server_default='Europe/Madrid'))
    op.add_column('members', sa.Column('units', sa.String(2), nullable=False, server_default='kg'))
    op.add_column('members', sa.Column('theme', sa.String(8), nullable=False, server_default='light'))
    op.add_column('sessions', sa.Column('device', sa.String(255), nullable=True))


def downgrade():
    op.drop_column('sessions', 'device')
    for name in ('theme', 'units', 'timezone'):
        op.drop_column('members', name)
