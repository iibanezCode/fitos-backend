"""Weekly session target per member, stored with the Monday from which it applies."""
from alembic import op
import sqlalchemy as sa

revision = '0013_weekly_session_target'
down_revision = '0012_body_measurements'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'weekly_session_targets',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('sessions_per_week', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_weekly_session_targets_member_id', 'weekly_session_targets', ['member_id'])
    op.create_index('uq_weekly_session_targets_member_week', 'weekly_session_targets',
                    ['member_id', 'effective_from'], unique=True)


def downgrade():
    op.drop_index('uq_weekly_session_targets_member_week', table_name='weekly_session_targets')
    op.drop_index('ix_weekly_session_targets_member_id', table_name='weekly_session_targets')
    op.drop_table('weekly_session_targets')
