"""Link recipe entries to their source while preserving their snapshots."""
from alembic import op
import sqlalchemy as sa

revision = '0009_entry_recipe'
down_revision = '0008_recipes'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('nutrition_entries') as batch:
        batch.add_column(sa.Column('recipe_id', sa.Uuid(), nullable=True))
        batch.create_foreign_key('fk_nutrition_entries_recipe_id', 'nutrition_recipes', ['recipe_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_nutrition_entries_recipe_id', 'nutrition_entries', ['recipe_id'])


def downgrade():
    op.drop_index('ix_nutrition_entries_recipe_id', table_name='nutrition_entries')
    with op.batch_alter_table('nutrition_entries') as batch:
        batch.drop_constraint('fk_nutrition_entries_recipe_id', type_='foreignkey')
        batch.drop_column('recipe_id')
