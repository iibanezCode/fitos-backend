"""Community blocks and in-app notifications."""
from alembic import op
import sqlalchemy as sa

revision = '0019_blocks_notifications'
down_revision = '0018_food_brand_barcode'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'community_blocks',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('blocker_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('blocked_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_community_blocks_pair', 'community_blocks', ['blocker_id', 'blocked_id'], unique=True)
    op.create_index('ix_community_blocks_blocked', 'community_blocks', ['blocked_id'])
    op.create_table(
        'notifications',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('actor_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=True),
        sa.Column('type', sa.String(32), nullable=False),
        sa.Column('group_name', sa.String(16), nullable=False),
        sa.Column('request_id', sa.Uuid(), nullable=True),
        sa.Column('is_read', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_notifications_member_created', 'notifications', ['member_id', 'created_at'])
    op.create_index('ix_notifications_actor', 'notifications', ['actor_id'])


def downgrade():
    op.drop_index('ix_notifications_actor', table_name='notifications')
    op.drop_index('ix_notifications_member_created', table_name='notifications')
    op.drop_table('notifications')
    op.drop_index('ix_community_blocks_blocked', table_name='community_blocks')
    op.drop_index('uq_community_blocks_pair', table_name='community_blocks')
    op.drop_table('community_blocks')
