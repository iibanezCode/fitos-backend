"""Daily nutrition targets and their effective dates."""
from alembic import op
import sqlalchemy as sa

revision = '0010_targets'
down_revision = '0009_entry_recipe'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'nutrition_targets',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('kcal', sa.Numeric(12, 4), nullable=False),
        sa.Column('protein', sa.Numeric(12, 4), nullable=False),
        sa.Column('carbs', sa.Numeric(12, 4), nullable=False),
        sa.Column('fat', sa.Numeric(12, 4), nullable=False),
        sa.Column('fiber', sa.Numeric(12, 4), nullable=True),
        sa.Column('source', sa.String(16), nullable=False, server_default='self'),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('effective_to', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_nutrition_targets_member_from', 'nutrition_targets', ['member_id', 'effective_from'], unique=True)


def downgrade():
    op.drop_table('nutrition_targets')
