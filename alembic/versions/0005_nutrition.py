"""Manual nutrition foods and meal labels."""
from alembic import op
import sqlalchemy as sa

revision = '0005_nutrition'
down_revision = '0004_session_drafts'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('nutrition_foods',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('basis', sa.String(2), nullable=False),
        *(sa.Column(key, sa.Numeric(12, 4), nullable=key in ('fiber', 'serving_size'))
          for key in ('kcal', 'protein', 'carbs', 'fat', 'fiber', 'serving_size')),
        sa.Column('source', sa.String(16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_nutrition_foods_member_id', 'nutrition_foods', ['member_id'])
    op.create_table('nutrition_meals',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('name', sa.String(60), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False))
    op.create_index('uq_nutrition_meals_member_position', 'nutrition_meals', ['member_id', 'position'], unique=True)


def downgrade():
    op.drop_index('uq_nutrition_meals_member_position', table_name='nutrition_meals')
    op.drop_table('nutrition_meals')
    op.drop_index('ix_nutrition_foods_member_id', table_name='nutrition_foods')
    op.drop_table('nutrition_foods')
