from alembic import op
import sqlalchemy as sa

revision = '0001_identity'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('members',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('email', sa.String(320), nullable=False),
        sa.Column('password_hash', sa.String(512), nullable=False),
        sa.Column('email_verified_at', sa.DateTime(timezone=True)),
        sa.Column('display_name', sa.String(255)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_members_email', 'members', ['email'], unique=True)
    op.create_table('sessions',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('previous_token_hash', sa.String(64)),
        sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True)))
    op.create_index('ix_sessions_member_id', 'sessions', ['member_id'])
    op.create_index('ix_sessions_token_hash', 'sessions', ['token_hash'], unique=True)
    op.create_index('ix_sessions_previous_token_hash', 'sessions', ['previous_token_hash'])
    op.create_table('email_tokens',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('purpose', sa.String(16), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_email_tokens_member_id', 'email_tokens', ['member_id'])
    op.create_index('ix_email_tokens_token_hash', 'email_tokens', ['token_hash'], unique=True)

def downgrade():
    op.drop_table('email_tokens')
    op.drop_table('sessions')
    op.drop_table('members')
