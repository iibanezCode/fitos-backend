"""Weight goal: one goal per member with the start kept when the goal changes."""
from alembic import op
import sqlalchemy as sa

revision = '0022_body_goal'
down_revision = '0021_cardio'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'body_goals',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('member_id', sa.Uuid(), sa.ForeignKey('members.id'), nullable=False),
        sa.Column('weight_kg', sa.Numeric(4, 1), nullable=False),
        sa.Column('start_kg', sa.Numeric(4, 1), nullable=False),
        sa.Column('set_on', sa.Date(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_body_goals_member_id', 'body_goals', ['member_id'], unique=True)


def downgrade():
    goals = op.get_bind().execute(sa.text('select count(*) from body_goals')).scalar_one()
    if goals:
        raise RuntimeError(f'Cannot downgrade 0022_body_goal: {goals} weight goal(s) exist; delete them first.')
    op.drop_index('uq_body_goals_member_id', table_name='body_goals')
    op.drop_table('body_goals')
