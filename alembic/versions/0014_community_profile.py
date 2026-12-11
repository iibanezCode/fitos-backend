"""Community profile (handle, bio, per-field visibility) and its audit events."""
from alembic import op
import sqlalchemy as sa

revision = '0014_community_profile'
down_revision = '0013_weekly_session_target'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'community_profiles',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('pseudonym', sa.String(32), nullable=False),
        sa.Column('handle', sa.String(30), nullable=True),
        sa.Column('handle_changed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('bio', sa.String(160), nullable=True),
        sa.Column('vis_display_name', sa.String(8), nullable=False, server_default='private'),
        sa.Column('vis_bio', sa.String(8), nullable=False, server_default='private'),
        sa.Column('vis_streak', sa.String(8), nullable=False, server_default='private'),
        sa.Column('vis_weekly_sessions', sa.String(8), nullable=False, server_default='private'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_community_profiles_member', 'community_profiles', ['member_id'], unique=True)
    op.create_index('uq_community_profiles_handle', 'community_profiles', ['handle'], unique=True)
    op.create_table(
        'community_audit_events',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('event', sa.String(32), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('actor', sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table('community_audit_events')
    op.drop_index('uq_community_profiles_handle', table_name='community_profiles')
    op.drop_index('uq_community_profiles_member', table_name='community_profiles')
    op.drop_table('community_profiles')
