"""Body measurements (weight and waist) per member and date."""
from alembic import op
import sqlalchemy as sa

revision = '0012_body_measurements'
down_revision = '0011_routine_lifecycle'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'body_measurements',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('weight_kg', sa.Numeric(4, 1), nullable=False),
        sa.Column('waist_cm', sa.Numeric(4, 1), nullable=True),
        sa.Column('note', sa.String(200), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_body_measurements_member_id', 'body_measurements', ['member_id'])
    op.create_index('uq_body_measurements_member_date', 'body_measurements',
                    ['member_id', 'date'], unique=True)


def downgrade():
    op.drop_index('uq_body_measurements_member_date', table_name='body_measurements')
    op.drop_index('ix_body_measurements_member_id', table_name='body_measurements')
    op.drop_table('body_measurements')
