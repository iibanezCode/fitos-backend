"""Community reports and the audit event target."""
from alembic import op
import sqlalchemy as sa

revision = '0020_reports'
down_revision = '0019_blocks_notifications'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'community_reports',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('reporter_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=True),
        sa.Column('reported_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=True),
        sa.Column('reported_handle', sa.String(30), nullable=True),
        sa.Column('reason', sa.String(24), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('snapshot', sa.JSON(), nullable=True),
        sa.Column('state', sa.String(10), nullable=False, server_default='open'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('operator_emailed', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('ix_community_reports_reporter_created', 'community_reports', ['reporter_id', 'created_at'])
    op.create_index('ix_community_reports_pair_state', 'community_reports', ['reporter_id', 'reported_id', 'state'])
    op.create_index('ix_community_reports_created', 'community_reports', ['created_at'])
    op.add_column('community_audit_events', sa.Column('target', sa.String(32), nullable=True))


def downgrade():
    with op.batch_alter_table('community_audit_events') as batch:
        batch.drop_column('target')
    op.drop_index('ix_community_reports_created', table_name='community_reports')
    op.drop_index('ix_community_reports_pair_state', table_name='community_reports')
    op.drop_index('ix_community_reports_reporter_created', table_name='community_reports')
    op.drop_table('community_reports')
