"""Member recipes and current-food ingredients."""
from alembic import op
import sqlalchemy as sa

revision = '0008_recipes'
down_revision = '0007_ai_conversations'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('nutrition_recipes',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('servings', sa.Numeric(12, 4), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_nutrition_recipes_member_id', 'nutrition_recipes', ['member_id'])
    op.create_index('uq_nutrition_recipes_member_name_ci', 'nutrition_recipes', ['member_id', sa.text('lower(name)')], unique=True)
    op.create_table('nutrition_recipe_ingredients',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('recipe_id', sa.Uuid(), sa.ForeignKey('nutrition_recipes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('food_id', sa.Uuid(), sa.ForeignKey('nutrition_foods.id'), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Numeric(12, 4), nullable=False),
        sa.Column('unit', sa.String(7), nullable=False))
    op.create_index('ix_nutrition_recipe_ingredients_recipe_id', 'nutrition_recipe_ingredients', ['recipe_id'])
    op.create_index('ix_nutrition_recipe_ingredients_food_id', 'nutrition_recipe_ingredients', ['food_id'])
    op.create_index('uq_nutrition_recipe_ingredients_food', 'nutrition_recipe_ingredients', ['recipe_id', 'food_id'], unique=True)
    op.create_index('uq_nutrition_recipe_ingredients_position', 'nutrition_recipe_ingredients', ['recipe_id', 'position'], unique=True)


def downgrade():
    op.drop_table('nutrition_recipe_ingredients')
    op.drop_table('nutrition_recipes')
