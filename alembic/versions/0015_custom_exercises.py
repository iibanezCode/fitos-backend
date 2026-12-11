"""Custom exercises (owner, kind, comparison key, archive date) and sessions without a routine."""
import unicodedata
from alembic import op
import sqlalchemy as sa

revision = '0015_custom_exercises'
down_revision = '0014_community_profile'
branch_labels = None
depends_on = None


def name_key(name):
    # Own copy on purpose: migrations do not import application code.
    decomposed = unicodedata.normalize('NFKD', name)
    stripped = ''.join(c for c in decomposed if not unicodedata.combining(c))
    return ' '.join(stripped.casefold().split())


def upgrade():
    with op.batch_alter_table('exercises') as batch:
        batch.add_column(sa.Column('member_id', sa.Uuid(), nullable=True))
        batch.add_column(sa.Column('kind', sa.String(16), nullable=False, server_default='strength'))
        batch.add_column(sa.Column('name_key', sa.String(255), nullable=True))
        batch.add_column(sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key('fk_exercises_member_id', 'members', ['member_id'], ['id'])
        batch.alter_column('slug', existing_type=sa.String(100), nullable=True)
        batch.alter_column('muscle_group', existing_type=sa.String(32), nullable=True)
        batch.alter_column('equipment', existing_type=sa.String(32), nullable=True)
        batch.drop_index('ix_exercises_name')
    conn = op.get_bind()
    exercises = sa.table('exercises', sa.column('id', sa.Uuid), sa.column('name', sa.String), sa.column('name_key', sa.String))
    for row in conn.execute(sa.select(exercises.c.id, exercises.c.name)).all():
        conn.execute(exercises.update().where(exercises.c.id == row.id).values(name_key=name_key(row.name)))
    with op.batch_alter_table('exercises') as batch:
        batch.alter_column('name_key', existing_type=sa.String(255), nullable=False)
    op.create_index('ix_exercises_name', 'exercises', ['name'])
    op.create_index('uq_exercises_catalog_name_key', 'exercises', ['name_key'], unique=True,
                    sqlite_where=sa.text('member_id IS NULL'), postgresql_where=sa.text('member_id IS NULL'))
    op.create_index('uq_exercises_member_name_key', 'exercises', ['member_id', 'name_key'], unique=True,
                    sqlite_where=sa.text('member_id IS NOT NULL'), postgresql_where=sa.text('member_id IS NOT NULL'))
    op.create_index('ix_exercises_member_id', 'exercises', ['member_id'])
    with op.batch_alter_table('workout_sessions') as batch:
        batch.alter_column('routine_id', existing_type=sa.Uuid(), nullable=True)


def downgrade():
    conn = op.get_bind()
    custom = conn.execute(sa.text('select count(*) from exercises where member_id is not null')).scalar_one()
    free = conn.execute(sa.text('select count(*) from workout_sessions where routine_id is null')).scalar_one()
    if custom or free:
        raise RuntimeError(f'Cannot downgrade 0015_custom_exercises: {custom} custom exercise(s) and {free} free session(s) '
                           'exist; delete them first.')
    op.drop_index('ix_exercises_member_id', table_name='exercises')
    op.drop_index('uq_exercises_member_name_key', table_name='exercises')
    op.drop_index('uq_exercises_catalog_name_key', table_name='exercises')
    op.drop_index('ix_exercises_name', table_name='exercises')
    with op.batch_alter_table('workout_sessions') as batch:
        batch.alter_column('routine_id', existing_type=sa.Uuid(), nullable=False)
    with op.batch_alter_table('exercises') as batch:
        batch.drop_constraint('fk_exercises_member_id', type_='foreignkey')
        batch.drop_column('member_id')
        batch.drop_column('kind')
        batch.drop_column('name_key')
        batch.drop_column('archived_at')
        batch.drop_column('created_at')
        batch.drop_column('updated_at')
        batch.alter_column('slug', existing_type=sa.String(100), nullable=False)
        batch.alter_column('muscle_group', existing_type=sa.String(32), nullable=False)
        batch.alter_column('equipment', existing_type=sa.String(32), nullable=False)
    op.create_index('ix_exercises_name', 'exercises', ['name'], unique=True)
