"""Demo data seed: ``python -m app.seed_demo [--reset]``.

Refuses to run unless FITOS_ALLOW_DEMO_SEED is exactly ``true``. Every demo member
uses the domain ``demo.fitos.local``; ``--reset`` deletes only those members and
everything they own. A rerun on the same day is a no-op (dates are relative to the
run day, so a later day needs ``--reset``).
"""
import argparse
import os
import sys

from sqlalchemy import delete, select

from app import clock
from app.models import (
    AiAction, AiConversation, AiMessage, EmailToken, Member, NutritionEntry, NutritionFood,
    NutritionMeal, NutritionRecipe, NutritionRecipeIngredient, NutritionTarget, Routine,
    RoutineExercise, Session, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet,
)
from app.security.passwords import hash_password

ALLOW_ENV_VAR = 'FITOS_ALLOW_DEMO_SEED'
DEMO_DOMAIN = 'demo.fitos.local'
DEMO_EMAIL = f'demo@{DEMO_DOMAIN}'
DEMO_PASSWORD = 'FitOS-Demo-2026!'
DEMO_DISPLAY_NAME = 'Álex Demo'


def allowed(environ=None):
    return (os.environ if environ is None else environ).get(ALLOW_ENV_VAR) == 'true'


def seed_member(db):
    member = Member(email=DEMO_EMAIL, password_hash=hash_password(DEMO_PASSWORD),
                    email_verified_at=clock.now(), display_name=DEMO_DISPLAY_NAME)
    db.add(member)
    db.flush()
    return member


def seed_routines(db, member, today):
    """Routines (active and archived) from the catalog. Filled in by T02."""


def seed_history(db, member, today):
    """Twelve weeks of finished sessions. Filled in by T02."""


def seed_nutrition(db, member, today):
    """Foods, recipes, target and logged days. Filled in by T02."""


def seed(db, today=None):
    """Create the demo member and its data unless it already exists. Returns True if created."""
    if db.scalar(select(Member).where(Member.email == DEMO_EMAIL)):
        return False
    today = today or clock.now().date()
    member = seed_member(db)
    seed_routines(db, member, today)
    seed_history(db, member, today)
    seed_nutrition(db, member, today)
    return True


def reset(db):
    """Delete the members of DEMO_DOMAIN and everything they own. Returns how many members.

    Child-to-parent order. When a table with a member_id is added to the models, add it here
    (tests/test_dem.py checks it). The exercise catalog is never touched.
    """
    ids = list(db.scalars(select(Member.id).where(Member.email.like(f'%@{DEMO_DOMAIN}'))))
    if not ids:
        return 0
    conversations = select(AiConversation.id).where(AiConversation.member_id.in_(ids))
    recipes = select(NutritionRecipe.id).where(NutritionRecipe.member_id.in_(ids))
    workouts = select(WorkoutSession.id).where(WorkoutSession.member_id.in_(ids))
    workout_exercises = select(WorkoutSessionExercise.id).where(WorkoutSessionExercise.session_id.in_(workouts))
    routines = select(Routine.id).where(Routine.member_id.in_(ids))
    for statement in (
        delete(AiAction).where(AiAction.conversation_id.in_(conversations)),
        delete(AiMessage).where(AiMessage.conversation_id.in_(conversations)),
        delete(AiConversation).where(AiConversation.member_id.in_(ids)),
        delete(NutritionEntry).where(NutritionEntry.member_id.in_(ids)),
        delete(NutritionMeal).where(NutritionMeal.member_id.in_(ids)),
        delete(NutritionTarget).where(NutritionTarget.member_id.in_(ids)),
        delete(NutritionRecipeIngredient).where(NutritionRecipeIngredient.recipe_id.in_(recipes)),
        delete(NutritionRecipe).where(NutritionRecipe.member_id.in_(ids)),
        delete(NutritionFood).where(NutritionFood.member_id.in_(ids)),
        delete(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id.in_(workout_exercises)),
        delete(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id.in_(workouts)),
        delete(WorkoutSession).where(WorkoutSession.member_id.in_(ids)),
        delete(RoutineExercise).where(RoutineExercise.routine_id.in_(routines)),
        delete(Routine).where(Routine.member_id.in_(ids)),
        delete(EmailToken).where(EmailToken.member_id.in_(ids)),
        delete(Session).where(Session.member_id.in_(ids)),
        delete(Member).where(Member.id.in_(ids)),
    ):
        db.execute(statement)
    return len(ids)


def main(argv=None, session_factory=None):
    parser = argparse.ArgumentParser(prog='python -m app.seed_demo', description='Seed the demo member.')
    parser.add_argument('--reset', action='store_true', help=f'delete the {DEMO_DOMAIN} members first')
    args = parser.parse_args(argv)
    if not allowed():
        print(f"Refusing to seed: set {ALLOW_ENV_VAR}=true to allow the demo seed.", file=sys.stderr)
        return 2
    if session_factory is None:
        from app.db import SessionLocal as session_factory
    with session_factory() as db:
        try:
            if args.reset:
                print(f'Removed {reset(db)} demo member(s).')
            print('Demo member created.' if seed(db) else 'Demo member already present; nothing changed.')
            db.commit()
        except Exception:
            db.rollback()
            raise
    return 0


if __name__ == '__main__':
    sys.exit(main())
