"""Professional collaboration: account kind, invitations, relations, grants and audit."""
from alembic import op
import sqlalchemy as sa

revision = '0023_professional_collaboration'
down_revision = '0022_body_goal'
branch_labels = None
depends_on = None

TABLES = ('pro_audit_events', 'pro_grants', 'pro_relations', 'pro_invitations')


def upgrade():
    with op.batch_alter_table('members') as batch:
        batch.add_column(sa.Column('account_type', sa.String(16), nullable=False, server_default='member'))
        batch.add_column(sa.Column('specialty', sa.String(16), nullable=True))
    op.create_table(
        'pro_invitations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('email', sa.String(320), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('professional_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=True),
    )
    op.create_index('ix_pro_invitations_member_id', 'pro_invitations', ['member_id'])
    op.create_index('ix_pro_invitations_email', 'pro_invitations', ['email'])
    op.create_index('uq_pro_invitations_pending', 'pro_invitations', ['member_id', 'email'], unique=True,
                    sqlite_where=sa.text("status = 'pending'"), postgresql_where=sa.text("status = 'pending'"))
    op.create_table(
        'pro_relations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('professional_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('invitation_id', sa.Uuid(), sa.ForeignKey('pro_invitations.id'), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ended_by', sa.String(16), nullable=True),
    )
    op.create_index('ix_pro_relations_member_id', 'pro_relations', ['member_id'])
    op.create_index('ix_pro_relations_professional_id', 'pro_relations', ['professional_id'])
    op.create_index('uq_pro_relations_active', 'pro_relations', ['member_id', 'professional_id'], unique=True,
                    sqlite_where=sa.text("status = 'active'"), postgresql_where=sa.text("status = 'active'"))
    op.create_table(
        'pro_grants',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('relation_id', sa.Uuid(), sa.ForeignKey('pro_relations.id'), nullable=False),
        sa.Column('scope', sa.String(16), nullable=False),
    )
    op.create_index('uq_pro_grants_relation_scope', 'pro_grants', ['relation_id', 'scope'], unique=True)
    op.create_table(
        'pro_audit_events',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('professional_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=True),
        sa.Column('professional_name', sa.String(320), nullable=False),
        sa.Column('kind', sa.String(32), nullable=False),
        sa.Column('scope', sa.String(64), nullable=True),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_pro_audit_events_member_id', 'pro_audit_events', ['member_id'])


def downgrade():
    conn = op.get_bind()
    professionals = conn.execute(sa.text("select count(*) from members where account_type = 'professional'")).scalar_one()
    rows = sum(conn.execute(sa.text(f'select count(*) from {t}')).scalar_one() for t in TABLES)
    if professionals or rows:
        raise RuntimeError(
            f'Cannot downgrade 0023_professional_collaboration: {professionals} professional account(s) and '
            f'{rows} collaboration row(s) exist; delete them first.')
    op.drop_index('ix_pro_audit_events_member_id', table_name='pro_audit_events')
    op.drop_table('pro_audit_events')
    op.drop_index('uq_pro_grants_relation_scope', table_name='pro_grants')
    op.drop_table('pro_grants')
    op.drop_index('uq_pro_relations_active', table_name='pro_relations')
    op.drop_index('ix_pro_relations_professional_id', table_name='pro_relations')
    op.drop_index('ix_pro_relations_member_id', table_name='pro_relations')
    op.drop_table('pro_relations')
    op.drop_index('uq_pro_invitations_pending', table_name='pro_invitations')
    op.drop_index('ix_pro_invitations_email', table_name='pro_invitations')
    op.drop_index('ix_pro_invitations_member_id', table_name='pro_invitations')
    op.drop_table('pro_invitations')
    with op.batch_alter_table('members') as batch:
        batch.drop_column('specialty')
        batch.drop_column('account_type')
