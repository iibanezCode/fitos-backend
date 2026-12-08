"""Nutrition entry snapshots."""
from alembic import op
import sqlalchemy as sa

revision = '0006_nutrition_entries'
down_revision = '0005_nutrition'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('nutrition_entries',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('meal_id', sa.Uuid(), sa.ForeignKey('nutrition_meals.id'), nullable=False),
        sa.Column('food_id', sa.Uuid(), sa.ForeignKey('nutrition_foods.id', ondelete='SET NULL'), nullable=True),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('source', sa.String(16), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('unit', sa.String(7), nullable=True),
        sa.Column('quantity', sa.Numeric(12, 4), nullable=True),
        *(sa.Column(key, sa.Numeric(12, 4), nullable=key == 'fiber') for key in ('kcal', 'protein', 'carbs', 'fat', 'fiber')),
        sa.Column('basis', sa.String(2), nullable=True),
        *(sa.Column(key, sa.Numeric(12, 4), nullable=True) for key in ('serving_size', 'base_kcal', 'base_protein', 'base_carbs', 'base_fat', 'base_fiber')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_nutrition_entries_member_date', 'nutrition_entries', ['member_id', 'date'])
    op.create_index('ix_nutrition_entries_meal_id', 'nutrition_entries', ['meal_id'])


def downgrade():
    op.drop_index('ix_nutrition_entries_meal_id', table_name='nutrition_entries')
    op.drop_index('ix_nutrition_entries_member_date', table_name='nutrition_entries')
    op.drop_table('nutrition_entries')
