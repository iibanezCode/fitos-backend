"""Versioned member workout drafts."""
from alembic import op
import sqlalchemy as sa

revision = '0004_session_drafts'
down_revision = '0003_catalog_routines'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('workout_sessions', sa.Column('version', sa.Integer(), nullable=False, server_default='1'))
    op.add_column('workout_sessions', sa.Column('draft_of', sa.Uuid(), nullable=True))
    op.create_index('uq_workout_sessions_draft_of', 'workout_sessions', ['draft_of'], unique=True)
    with op.batch_alter_table('workout_session_sets') as batch:
        batch.alter_column('target_reps', existing_type=sa.Integer(), nullable=True)


def downgrade():
    op.execute('UPDATE workout_session_sets SET target_reps = COALESCE(reps, 1) WHERE target_reps IS NULL')
    with op.batch_alter_table('workout_session_sets') as batch:
        batch.alter_column('target_reps', existing_type=sa.Integer(), nullable=False)
    op.drop_index('uq_workout_sessions_draft_of', table_name='workout_sessions')
    with op.batch_alter_table('workout_sessions') as batch:
        batch.drop_column('draft_of')
        batch.drop_column('version')
