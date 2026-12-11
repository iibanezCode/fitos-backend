"""Shared 24-hour cache of Open Food Facts products."""
from alembic import op
import sqlalchemy as sa

revision = '0017_off_product_cache'
down_revision = '0016_friend_requests'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'off_product_cache',
        sa.Column('code', sa.String(14), primary_key=True),
        sa.Column('product', sa.JSON(), nullable=False),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table('off_product_cache')
