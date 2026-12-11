"""Brand and barcode of foods saved from Open Food Facts."""
from alembic import op
import sqlalchemy as sa

revision = '0018_food_brand_barcode'
down_revision = '0017_off_product_cache'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('nutrition_foods') as batch:
        batch.add_column(sa.Column('brand', sa.String(120), nullable=True))
        batch.add_column(sa.Column('barcode', sa.String(14), nullable=True))
    op.create_index('uq_nutrition_foods_member_barcode', 'nutrition_foods', ['member_id', 'barcode'], unique=True,
                    sqlite_where=sa.text('barcode IS NOT NULL'), postgresql_where=sa.text('barcode IS NOT NULL'))


def downgrade():
    op.drop_index('uq_nutrition_foods_member_barcode', table_name='nutrition_foods')
    with op.batch_alter_table('nutrition_foods') as batch:
        batch.drop_column('barcode')
        batch.drop_column('brand')
