"""Friend requests and friendships of the community."""
from alembic import op
import sqlalchemy as sa

revision = '0016_friend_requests'
down_revision = '0015_custom_exercises'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'friend_requests',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('sender_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('recipient_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('status', sa.String(10), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_friend_requests_sender_created', 'friend_requests', ['sender_id', 'created_at'])
    op.create_index('ix_friend_requests_recipient', 'friend_requests', ['recipient_id', 'status'])
    op.create_index('uq_friend_requests_pending', 'friend_requests', ['sender_id', 'recipient_id'], unique=True,
                    sqlite_where=sa.text("status = 'pending'"), postgresql_where=sa.text("status = 'pending'"))
    op.create_table(
        'friendships',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_low_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('member_high_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('since', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_friendships_pair', 'friendships', ['member_low_id', 'member_high_id'], unique=True)
    op.create_index('ix_friendships_high', 'friendships', ['member_high_id'])


def downgrade():
    op.drop_index('ix_friendships_high', table_name='friendships')
    op.drop_index('uq_friendships_pair', table_name='friendships')
    op.drop_table('friendships')
    op.drop_index('uq_friend_requests_pending', table_name='friend_requests')
    op.drop_index('ix_friend_requests_recipient', table_name='friend_requests')
    op.drop_index('ix_friend_requests_sender_created', table_name='friend_requests')
    op.drop_table('friend_requests')
