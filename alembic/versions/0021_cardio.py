"""Cardio: session and routine kind, cardio entries, routine duration and distance targets, catalog cardio exercises."""
import unicodedata
from uuid import UUID, uuid5
from alembic import op
import sqlalchemy as sa

revision = '0021_cardio'
down_revision = '0020_reports'
branch_labels = None
depends_on = None

NAMESPACE = UUID('57da721a-9baa-41ca-9067-56b9020d6ed9')
# Own copy on purpose: migrations do not import application code.
CARDIO = [
    ('running', 'Correr'),
    ('walking', 'Caminar'),
    ('cycling', 'Bicicleta'),
    ('rowing', 'Remo'),
    ('elliptical', 'Elíptica'),
    ('swimming', 'Natación'),
]


def name_key(name):
    decomposed = unicodedata.normalize('NFKD', name)
    stripped = ''.join(c for c in decomposed if not unicodedata.combining(c))
    return ' '.join(stripped.casefold().split())


def catalog_ids():
    return [uuid5(NAMESPACE, slug) for slug, _ in CARDIO]


def upgrade():
    op.add_column('workout_sessions', sa.Column('kind', sa.String(16), nullable=False, server_default='strength'))
    op.add_column('routines', sa.Column('kind', sa.String(16), nullable=False, server_default='strength'))
    with op.batch_alter_table('routine_exercises') as batch:
        batch.add_column(sa.Column('target_duration_s', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('target_distance_km', sa.Numeric(6, 2), nullable=True))
        batch.alter_column('target_sets', existing_type=sa.Integer(), nullable=True)
        batch.alter_column('target_reps', existing_type=sa.Integer(), nullable=True)
    op.create_table(
        'workout_cardio_entries',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('session_id', sa.Uuid(), sa.ForeignKey('workout_sessions.id'), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('exercise_id', sa.Uuid(), sa.ForeignKey('exercises.id'), nullable=False),
        sa.Column('duration_s', sa.Integer(), nullable=True),
        sa.Column('distance_km', sa.Numeric(6, 2), nullable=True),
        sa.Column('avg_hr', sa.Integer(), nullable=True),
        sa.Column('notes', sa.String(500), nullable=True),
        sa.Column('target_duration_s', sa.Integer(), nullable=True),
        sa.Column('target_distance_km', sa.Numeric(6, 2), nullable=True),
        sa.Column('running_since', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_workout_cardio_entries_session_id', 'workout_cardio_entries', ['session_id'])
    op.create_index('ix_workout_cardio_entries_exercise_id', 'workout_cardio_entries', ['exercise_id'])
    op.create_index('uq_workout_cardio_entries_position', 'workout_cardio_entries', ['session_id', 'position'], unique=True)
    exercises = sa.table('exercises', sa.column('id', sa.Uuid), sa.column('slug', sa.String), sa.column('name', sa.String),
                         sa.column('name_key', sa.String), sa.column('kind', sa.String))
    op.bulk_insert(exercises, [{'id': uuid5(NAMESPACE, slug), 'slug': slug, 'name': name, 'name_key': name_key(name), 'kind': 'cardio'}
                               for slug, name in CARDIO])


def downgrade():
    conn = op.get_bind()
    ids = catalog_ids()
    exercises = sa.table('exercises', sa.column('id', sa.Uuid), sa.column('kind', sa.String), sa.column('member_id', sa.Uuid))
    routines_t = sa.table('routines', sa.column('kind', sa.String))
    sessions_t = sa.table('workout_sessions', sa.column('kind', sa.String))
    entries_t = sa.table('workout_cardio_entries', sa.column('id', sa.Uuid))
    items_t = sa.table('routine_exercises', sa.column('exercise_id', sa.Uuid), sa.column('target_sets', sa.Integer),
                       sa.column('target_reps', sa.Integer))
    done_t = sa.table('workout_session_exercises', sa.column('exercise_id', sa.Uuid))

    def count(table, *where):
        return conn.execute(sa.select(sa.func.count()).select_from(table).where(*where)).scalar_one()

    custom = count(exercises, exercises.c.kind == 'cardio', exercises.c.member_id.is_not(None))
    routines = count(routines_t, routines_t.c.kind == 'cardio')
    sessions = count(sessions_t, sessions_t.c.kind == 'cardio')
    entries = count(entries_t)
    items = count(items_t, items_t.c.exercise_id.in_(ids))
    done = count(done_t, done_t.c.exercise_id.in_(ids))
    nulls = count(items_t, sa.or_(items_t.c.target_sets.is_(None), items_t.c.target_reps.is_(None)))
    if custom or routines or sessions or entries or items or done or nulls:
        raise RuntimeError(
            f'Cannot downgrade 0021_cardio: {custom} cardio exercise(s) of members, {routines} cardio routine(s), '
            f'{sessions} cardio session(s), {entries} cardio entr(ies), {items} routine item(s) and {done} session exercise(s) '
            f'on the catalog cardio exercises and {nulls} routine item(s) without sets or reps exist; delete them first.')
    op.drop_index('uq_workout_cardio_entries_position', table_name='workout_cardio_entries')
    op.drop_index('ix_workout_cardio_entries_exercise_id', table_name='workout_cardio_entries')
    op.drop_index('ix_workout_cardio_entries_session_id', table_name='workout_cardio_entries')
    op.drop_table('workout_cardio_entries')
    conn.execute(exercises.delete().where(exercises.c.id.in_(ids)))
    with op.batch_alter_table('routine_exercises') as batch:
        batch.alter_column('target_sets', existing_type=sa.Integer(), nullable=False)
        batch.alter_column('target_reps', existing_type=sa.Integer(), nullable=False)
        batch.drop_column('target_distance_km')
        batch.drop_column('target_duration_s')
    with op.batch_alter_table('routines') as batch:
        batch.drop_column('kind')
    with op.batch_alter_table('workout_sessions') as batch:
        batch.drop_column('kind')
