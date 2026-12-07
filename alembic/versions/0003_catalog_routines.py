"""Create the catalog, routines and immutable workout snapshots."""
from uuid import UUID, uuid5
from alembic import op
import sqlalchemy as sa

revision = '0003_catalog_routines'
down_revision = '0002_profile'
branch_labels = None
depends_on = None
NAMESPACE = UUID('57da721a-9baa-41ca-9067-56b9020d6ed9')
SEED = [
    {'slug': 'bench-press', 'name': 'Press banca', 'muscle_group': 'chest', 'equipment': 'barbell'},
    {'slug': 'incline-bench-press', 'name': 'Press banca inclinado', 'muscle_group': 'chest', 'equipment': 'barbell'},
    {'slug': 'decline-bench-press', 'name': 'Press banca declinado', 'muscle_group': 'chest', 'equipment': 'barbell'},
    {'slug': 'dumbbell-bench-press', 'name': 'Press con mancuernas', 'muscle_group': 'chest', 'equipment': 'dumbbell'},
    {'slug': 'incline-dumbbell-press', 'name': 'Press inclinado con mancuernas', 'muscle_group': 'chest', 'equipment': 'dumbbell'},
    {'slug': 'dumbbell-fly', 'name': 'Aperturas con mancuernas', 'muscle_group': 'chest', 'equipment': 'dumbbell'},
    {'slug': 'cable-crossover', 'name': 'Cruce de poleas', 'muscle_group': 'chest', 'equipment': 'cable'},
    {'slug': 'chest-dip', 'name': 'Fondos en paralelas', 'muscle_group': 'chest', 'equipment': 'bodyweight'},
    {'slug': 'push-up', 'name': 'Flexiones', 'muscle_group': 'chest', 'equipment': 'bodyweight'},
    {'slug': 'machine-chest-press', 'name': 'Press de pecho en máquina', 'muscle_group': 'chest', 'equipment': 'machine'},
    {'slug': 'pec-deck', 'name': 'Aperturas en máquina', 'muscle_group': 'chest', 'equipment': 'machine'},
    {'slug': 'deadlift', 'name': 'Peso muerto', 'muscle_group': 'back', 'equipment': 'barbell'},
    {'slug': 'barbell-row', 'name': 'Remo con barra', 'muscle_group': 'back', 'equipment': 'barbell'},
    {'slug': 'dumbbell-row', 'name': 'Remo con mancuerna', 'muscle_group': 'back', 'equipment': 'dumbbell'},
    {'slug': 'seated-cable-row', 'name': 'Remo en polea baja', 'muscle_group': 'back', 'equipment': 'cable'},
    {'slug': 'lat-pulldown', 'name': 'Jalón al pecho', 'muscle_group': 'back', 'equipment': 'cable'},
    {'slug': 'pull-up', 'name': 'Dominadas', 'muscle_group': 'back', 'equipment': 'bodyweight'},
    {'slug': 'chin-up', 'name': 'Dominadas supinas', 'muscle_group': 'back', 'equipment': 'bodyweight'},
    {'slug': 't-bar-row', 'name': 'Remo en barra T', 'muscle_group': 'back', 'equipment': 'barbell'},
    {'slug': 'straight-arm-pulldown', 'name': 'Pullover en polea', 'muscle_group': 'back', 'equipment': 'cable'},
    {'slug': 'inverted-row', 'name': 'Remo invertido', 'muscle_group': 'back', 'equipment': 'bodyweight'},
    {'slug': 'overhead-press', 'name': 'Press militar', 'muscle_group': 'shoulders', 'equipment': 'barbell'},
    {'slug': 'dumbbell-shoulder-press', 'name': 'Press de hombros con mancuernas', 'muscle_group': 'shoulders', 'equipment': 'dumbbell'},
    {'slug': 'arnold-press', 'name': 'Press Arnold', 'muscle_group': 'shoulders', 'equipment': 'dumbbell'},
    {'slug': 'lateral-raise', 'name': 'Elevaciones laterales', 'muscle_group': 'shoulders', 'equipment': 'dumbbell'},
    {'slug': 'front-raise', 'name': 'Elevaciones frontales', 'muscle_group': 'shoulders', 'equipment': 'dumbbell'},
    {'slug': 'rear-delt-fly', 'name': 'Pájaros', 'muscle_group': 'shoulders', 'equipment': 'dumbbell'},
    {'slug': 'face-pull', 'name': 'Face pull', 'muscle_group': 'shoulders', 'equipment': 'cable'},
    {'slug': 'upright-row', 'name': 'Remo al mentón', 'muscle_group': 'shoulders', 'equipment': 'barbell'},
    {'slug': 'shrug', 'name': 'Encogimientos de hombros', 'muscle_group': 'traps', 'equipment': 'dumbbell'},
    {'slug': 'barbell-curl', 'name': 'Curl con barra', 'muscle_group': 'biceps', 'equipment': 'barbell'},
    {'slug': 'dumbbell-curl', 'name': 'Curl con mancuernas', 'muscle_group': 'biceps', 'equipment': 'dumbbell'},
    {'slug': 'hammer-curl', 'name': 'Curl martillo', 'muscle_group': 'biceps', 'equipment': 'dumbbell'},
    {'slug': 'preacher-curl', 'name': 'Curl predicador', 'muscle_group': 'biceps', 'equipment': 'barbell'},
    {'slug': 'cable-curl', 'name': 'Curl en polea', 'muscle_group': 'biceps', 'equipment': 'cable'},
    {'slug': 'overhead-triceps-extension', 'name': 'Extensión de tríceps', 'muscle_group': 'triceps', 'equipment': 'dumbbell'},
    {'slug': 'skull-crusher', 'name': 'Press francés', 'muscle_group': 'triceps', 'equipment': 'barbell'},
    {'slug': 'close-grip-bench-press', 'name': 'Press banca agarre cerrado', 'muscle_group': 'triceps', 'equipment': 'barbell'},
    {'slug': 'triceps-pushdown', 'name': 'Jalón de tríceps en polea', 'muscle_group': 'triceps', 'equipment': 'cable'},
    {'slug': 'bench-dip', 'name': 'Fondos en banco', 'muscle_group': 'triceps', 'equipment': 'bodyweight'},
    {'slug': 'back-squat', 'name': 'Sentadilla trasera', 'muscle_group': 'quads', 'equipment': 'barbell'},
    {'slug': 'front-squat', 'name': 'Sentadilla frontal', 'muscle_group': 'quads', 'equipment': 'barbell'},
    {'slug': 'goblet-squat', 'name': 'Sentadilla goblet', 'muscle_group': 'quads', 'equipment': 'dumbbell'},
    {'slug': 'hack-squat', 'name': 'Sentadilla hack', 'muscle_group': 'quads', 'equipment': 'machine'},
    {'slug': 'leg-press', 'name': 'Prensa de piernas', 'muscle_group': 'quads', 'equipment': 'machine'},
    {'slug': 'romanian-deadlift', 'name': 'Peso muerto rumano', 'muscle_group': 'hamstrings', 'equipment': 'barbell'},
    {'slug': 'lunge', 'name': 'Zancadas', 'muscle_group': 'quads', 'equipment': 'dumbbell'},
    {'slug': 'bulgarian-split-squat', 'name': 'Sentadilla búlgara', 'muscle_group': 'quads', 'equipment': 'dumbbell'},
    {'slug': 'leg-extension', 'name': 'Extensión de cuádriceps', 'muscle_group': 'quads', 'equipment': 'machine'},
    {'slug': 'leg-curl', 'name': 'Curl femoral', 'muscle_group': 'hamstrings', 'equipment': 'machine'},
    {'slug': 'hip-thrust', 'name': 'Hip thrust', 'muscle_group': 'glutes', 'equipment': 'barbell'},
    {'slug': 'glute-bridge', 'name': 'Puente de glúteos', 'muscle_group': 'glutes', 'equipment': 'bodyweight'},
    {'slug': 'good-morning', 'name': 'Buenos días', 'muscle_group': 'hamstrings', 'equipment': 'barbell'},
    {'slug': 'standing-calf-raise', 'name': 'Elevación de gemelos de pie', 'muscle_group': 'calves', 'equipment': 'machine'},
    {'slug': 'seated-calf-raise', 'name': 'Elevación de gemelos sentado', 'muscle_group': 'calves', 'equipment': 'machine'},
    {'slug': 'plank', 'name': 'Plancha', 'muscle_group': 'core', 'equipment': 'bodyweight'},
    {'slug': 'cable-crunch', 'name': 'Crunch en polea', 'muscle_group': 'core', 'equipment': 'cable'},
    {'slug': 'hanging-leg-raise', 'name': 'Elevación de piernas colgado', 'muscle_group': 'core', 'equipment': 'bodyweight'},
    {'slug': 'ab-wheel', 'name': 'Rueda abdominal', 'muscle_group': 'core', 'equipment': 'bodyweight'},
    {'slug': 'farmer-walk', 'name': 'Paseo del granjero', 'muscle_group': 'core', 'equipment': 'dumbbell'},
]


def upgrade():
    op.create_table('exercises',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('slug', sa.String(100), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('muscle_group', sa.String(32), nullable=False),
        sa.Column('equipment', sa.String(32), nullable=False),
    )
    op.create_index('ix_exercises_slug', 'exercises', ['slug'], unique=True)
    op.create_index('ix_exercises_name', 'exercises', ['name'], unique=True)
    op.create_table('routines',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('member_id', sa.Uuid, sa.ForeignKey('members.id'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('notes', sa.String(2000), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_routines_member_id', 'routines', ['member_id'])
    op.create_table('routine_exercises',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('routine_id', sa.Uuid, sa.ForeignKey('routines.id'), nullable=False),
        sa.Column('position', sa.Integer, nullable=False),
        sa.Column('exercise_id', sa.Uuid, sa.ForeignKey('exercises.id'), nullable=False),
        sa.Column('target_sets', sa.Integer, nullable=False),
        sa.Column('target_reps', sa.Integer, nullable=False),
        sa.Column('notes', sa.String(500), nullable=True),
    )
    op.create_index('ix_routine_exercises_routine_id', 'routine_exercises', ['routine_id'])
    op.create_index('ix_routine_exercises_exercise_id', 'routine_exercises', ['exercise_id'])
    op.create_index('ix_routine_exercises_position', 'routine_exercises', ['routine_id', 'position'], unique=True)
    op.create_table('workout_sessions',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('member_id', sa.Uuid, sa.ForeignKey('members.id'), nullable=False),
        sa.Column('routine_id', sa.Uuid, sa.ForeignKey('routines.id'), nullable=False),
        sa.Column('routine_name', sa.String(255), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_workout_sessions_member_id', 'workout_sessions', ['member_id'])
    op.create_index('ix_workout_sessions_routine_id', 'workout_sessions', ['routine_id'])
    op.create_table('workout_session_exercises',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('session_id', sa.Uuid, sa.ForeignKey('workout_sessions.id'), nullable=False),
        sa.Column('position', sa.Integer, nullable=False),
        sa.Column('exercise_id', sa.Uuid, sa.ForeignKey('exercises.id'), nullable=False),
        sa.Column('notes', sa.String(500), nullable=True),
    )
    op.create_index('ix_workout_session_exercises_session_id', 'workout_session_exercises', ['session_id'])
    op.create_index('ix_workout_session_exercises_exercise_id', 'workout_session_exercises', ['exercise_id'])
    op.create_table('workout_session_sets',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('session_exercise_id', sa.Uuid, sa.ForeignKey('workout_session_exercises.id'), nullable=False),
        sa.Column('position', sa.Integer, nullable=False),
        sa.Column('target_reps', sa.Integer, nullable=False),
        sa.Column('weight_kg', sa.Numeric(7, 2), nullable=True),
        sa.Column('reps', sa.Integer, nullable=True),
        sa.Column('completed', sa.Boolean, nullable=False, server_default='false'),
    )
    op.create_index('ix_workout_session_sets_session_exercise_id', 'workout_session_sets', ['session_exercise_id'])
    catalog = sa.table('exercises', sa.column('id', sa.Uuid),
                       *(sa.column(name, sa.String) for name in ('slug', 'name', 'muscle_group', 'equipment')))
    op.bulk_insert(catalog, [dict(id=uuid5(NAMESPACE, item['slug']), **item) for item in SEED])


def downgrade():
    op.drop_table('workout_session_sets')
    op.drop_table('workout_session_exercises')
    op.drop_table('workout_sessions')
    op.drop_table('routine_exercises')
    op.drop_table('routines')
    op.drop_table('exercises')
