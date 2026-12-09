"""Assistant conversations, messages, actions and expiry audit."""
from alembic import op
import sqlalchemy as sa

revision = '0007_ai_conversations'
down_revision = '0006_nutrition_entries'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ai_conversations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(60), nullable=True),
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_ai_conversations_member_last_message', 'ai_conversations', ['member_id', 'last_message_at'])

    op.create_table('ai_messages',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('conversation_id', sa.Uuid(), sa.ForeignKey('ai_conversations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(16), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('range_from', sa.Date(), nullable=True),
        sa.Column('range_to', sa.Date(), nullable=True),
        sa.Column('facts', sa.JSON(), nullable=False),
        sa.Column('sources', sa.JSON(), nullable=False),
        sa.Column('refusal', sa.String(16), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_ai_messages_conversation_position', 'ai_messages', ['conversation_id', 'position'], unique=True)

    op.create_table('ai_actions',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('conversation_id', sa.Uuid(), sa.ForeignKey('ai_conversations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('message_id', sa.Uuid(), sa.ForeignKey('ai_messages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('type', sa.String(32), nullable=False),
        sa.Column('status', sa.String(16), nullable=False, server_default='pending'),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('uq_ai_actions_message_id', 'ai_actions', ['message_id'], unique=True)
    op.create_index('ix_ai_actions_conversation_id', 'ai_actions', ['conversation_id'])

    op.create_table('ai_expiry_audit',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('conversation_id', sa.String(36), nullable=False),
        sa.Column('expired_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('code', sa.String(32), nullable=False))


def downgrade():
    op.drop_table('ai_expiry_audit')
    op.drop_index('ix_ai_actions_conversation_id', table_name='ai_actions')
    op.drop_index('uq_ai_actions_message_id', table_name='ai_actions')
    op.drop_table('ai_actions')
    op.drop_index('ix_ai_messages_conversation_position', table_name='ai_messages')
    op.drop_table('ai_messages')
    op.drop_index('ix_ai_conversations_member_last_message', table_name='ai_conversations')
    op.drop_table('ai_conversations')
