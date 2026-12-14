"""Demo data seed: ``python -m app.seed_demo [--reset]``.

Refuses to run unless FITOS_ALLOW_DEMO_SEED is exactly ``true``. Every demo member
uses the domain ``demo.fitos.local``; ``--reset`` deletes only those members and
everything they own. A rerun on the same day is a no-op (dates are relative to the
run day, so a later day needs ``--reset``).
"""
import argparse
import os
import sys
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid5

from sqlalchemy import delete, select

from app import clock
from app.config import settings
from app.models import (
    AiAction, AiConversation, AiMessage, BodyGoal, BodyMeasurement, CommunityBlock, CommunityProfile, CommunityReport, EmailToken, FriendRequest, Friendship, Member, Notification, NutritionEntry, NutritionFood,
    NutritionMeal, NutritionRecipe, NutritionRecipeIngredient, NutritionTarget, Routine,
    RoutineExercise, Session, WeeklySessionTarget, WorkoutCardioEntry, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet,
)
from app.catalog.seed import NAMESPACE
from app.models import Exercise, ProAuditEvent, ProGrant, ProInvitation, ProRelation
from app.nutrition.calc import MACROS, compute, recipe_values
from app.nutrition.meals import DEFAULTS as MEAL_NAMES
from app.nutrition.recipes import recipe_items
from app.progress.service import local_zone
from app.routines.snapshot import start_from_routine
from app.pro import rules as pro_rules, service as pro_service
from app.security import tokens
from app.security.passwords import hash_password
from app.workouts.service import default_name, ordered_exercises, ordered_sets

ALLOW_ENV_VAR = 'FITOS_ALLOW_DEMO_SEED'
DEMO_DOMAIN = 'demo.fitos.local'
DEMO_EMAIL = f'demo@{DEMO_DOMAIN}'
DEMO_PASSWORD = 'FitOS-Demo-2026!'
DEMO_DISPLAY_NAME = 'Álex Demo'
TRAINER_EMAIL = f'entrenador@{DEMO_DOMAIN}'
TRAINER_NAME = 'Coach Demo'
TRAINER_SCOPES = ['training', 'progress']
PENDING_EMAIL = f'invitado@{DEMO_DOMAIN}'
PENDING_SCOPES = ['nutrition']


def allowed(environ=None):
    return (os.environ if environ is None else environ).get(ALLOW_ENV_VAR) == 'true'


def seed_member(db):
    member = Member(email=DEMO_EMAIL, password_hash=hash_password(DEMO_PASSWORD),
                    email_verified_at=clock.now(), display_name=DEMO_DISPLAY_NAME)
    db.add(member)
    db.flush()
    return member


# Routines: (name, notes, archived, [(slug, sets, reps, note, base_kg, kg_per_week)]). The first
# exercise is the main lift. Weights of week k are base_kg + kg_per_week * k.
ROUTINES = [
    ('Empuje: pecho, hombro y tríceps', 'Día de empuje. Calienta con dos series ligeras antes del press.', False, [
        ('bench-press', 4, 8, 'Controla la bajada y pausa un segundo en el pecho.', '60', '1.25'),
        ('overhead-press', 3, 10, 'Glúteos apretados, sin arquear la espalda.', '35', '0.5'),
        ('incline-dumbbell-press', 3, 10, 'Banco a 30 grados.', '20', '0.5'),
        ('lateral-raise', 3, 15, 'Peso ligero y sin balanceo.', '8', '0.25'),
        ('triceps-pushdown', 3, 12, 'Codos pegados al cuerpo.', '25', '0.5'),
    ]),
    ('Tirón: espalda y bíceps', 'Día de tirón. Prioriza la técnica en el peso muerto.', False, [
        ('deadlift', 3, 5, 'Espalda neutra y barra pegada a las piernas.', '100', '2.5'),
        ('barbell-row', 4, 8, 'Torso a 45 grados y tirón hacia el ombligo.', '55', '1.25'),
        ('lat-pulldown', 3, 10, 'Baja la barra hasta la clavícula.', '50', '1'),
        ('face-pull', 3, 15, 'Abre bien los codos al final del gesto.', '20', '0.5'),
        ('dumbbell-curl', 3, 12, 'Sin impulso con la espalda.', '12', '0.25'),
    ]),
    ('Pierna y glúteo', 'Día de pierna. Descansa dos minutos entre series pesadas.', False, [
        ('back-squat', 4, 6, 'Rodillas alineadas con las puntas de los pies.', '80', '2.5'),
        ('romanian-deadlift', 3, 8, 'Cadera atrás y barra cerca de las piernas.', '70', '1.25'),
        ('leg-press', 3, 12, 'No bloquees las rodillas arriba.', '140', '2.5'),
        ('leg-curl', 3, 12, 'Bajada lenta de tres segundos.', '40', '1'),
        ('standing-calf-raise', 4, 15, 'Pausa arriba y rango completo.', '60', '1'),
    ]),
    ('Cuerpo completo (iniciación)', 'Rutina de iniciación que ya no uso; archivada.', True, [
        ('goblet-squat', 3, 12, 'Sujeta la mancuerna junto al pecho.', None, None),
        ('dumbbell-bench-press', 3, 10, 'Recorrido completo.', None, None),
        ('dumbbell-row', 3, 10, 'Apoya la mano libre en el banco.', None, None),
        ('dumbbell-shoulder-press', 3, 10, 'Sentado con la espalda apoyada.', None, None),
        ('cable-crunch', 3, 15, 'Redondea la espalda al contraer.', None, None),
    ]),
]
HISTORY_WEEKS = 12
SESSION_DAYS = (0, 2, 4)  # days after the Monday of each calendar week (Mon, Wed, Fri), one per active routine
MEASUREMENT_OFFSETS = range(-82, 1, 2)  # days relative to today: 42 measurements, the last one today
WEIGHT_START, WEIGHT_END = Decimal('84.0'), Decimal('79.5')
GOAL_WEIGHT = Decimal('77.0')  # below every seeded weight: a loss not yet reached
WAIST_START, WAIST_END = Decimal('92.0'), Decimal('87.5')
WEIGHT_NOISE = ('0.3', '-0.2', '0.1', '-0.3', '0.2', '0', '-0.1', '0.25')  # kg, fixed pattern (no randomness)
WAIST_NOISE = ('-0.2', '0.3', '0', '0.2', '-0.3', '0.1')  # cm
TARGET_SESSIONS = 3
NUTRITION_DAYS = 28


def local_at(zone, day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), tzinfo=zone).astimezone(timezone.utc)


def seed_routines(db, member, today):
    """Three active routines and one archived, from the reviewed catalog."""
    zone = local_zone(member)
    for index, (name, notes, archived, exercises) in enumerate(ROUTINES):
        routine = Routine(member_id=member.id, name=name, notes=notes,
                          created_at=local_at(zone, today - timedelta(days=90), 9, index),
                          archived_at=local_at(zone, today - timedelta(days=85), 9) if archived else None)
        db.add(routine)
        db.flush()
        for position, (slug, sets, reps, note, _, _) in enumerate(exercises):
            exercise_id = uuid5(NAMESPACE, slug)
            if db.get(Exercise, exercise_id) is None:
                raise RuntimeError(f'Exercise catalog not loaded: missing {slug}')
            db.add(RoutineExercise(routine_id=routine.id, position=position, exercise_id=exercise_id,
                                   target_sets=sets, target_reps=reps, notes=note))
        db.flush()


def seed_history(db, member, today):
    """36 finished sessions in the 12 complete Monday-Sunday weeks before the current one (Mon, Wed, Fri),
    plus those sessions of the current week that fall strictly before today (none today or later).

    The streak never counts the current week. Weights continue the routine's weekly progression.
    """
    zone = local_zone(member)
    active = [spec for spec in ROUTINES if not spec[2]]
    monday = today - timedelta(days=today.weekday())
    for week in range(HISTORY_WEEKS + 1):  # the last one is the current week
        for slot, (name, _, _, exercises) in enumerate(active):
            day = monday - timedelta(days=7 * (HISTORY_WEEKS - week)) + timedelta(days=SESSION_DAYS[slot])
            if day >= today:
                continue
            started = local_at(zone, day, 18, 30 + (week * 5 + slot * 7) % 20)
            routine = db.scalar(select(Routine).where(Routine.member_id == member.id, Routine.name == name))
            session = start_from_routine(db, member, routine, started)
            for row in ordered_exercises(db, session):
                _, _, reps, _, base, step = exercises[row.position]
                sets = ordered_sets(db, row)
                weight = (Decimal(base) + Decimal(step) * week).quantize(Decimal('0.01'))
                for position, item in enumerate(sets):
                    short = position == len(sets) - 1 and (week + slot) % 3 == 0
                    item.weight_kg, item.reps, item.completed = weight, reps - 1 if short else reps, True
            session.finished_at = started + timedelta(minutes=50 + (week * 7 + slot * 3) % 25)
            session.version = 2
    db.flush()

# Cardio sessions: (entries, ...) with each entry (slug, seconds, km or None, average heart rate or None, notes).
# Tuesdays of the last six complete weeks and Saturdays of the last three come first, in time order; the
# Tuesday of the current week and today (07:00, 14 minutes so that it ends by 07:15) follow.
CARDIO_PLAN = {
    'tuesday': [
        [('running', 2400, '5.00', 148, None)],
        [('walking', 3300, '4.20', None, 'Paseo largo al sol.')],
        [('cycling', 2700, '12.50', 135, None)],
        [('walking', 600, '0.80', None, 'Calentamiento.'), ('running', 1800, '4.60', 152, None)],
        [('elliptical', 1800, None, 132, 'Sin distancia en la máquina.')],
        [('running', 2520, '5.30', 150, None)],
    ],
    'saturday': [
        [('walking', 3600, '4.60', None, None)],
        [('cycling', 3000, '14.00', 138, 'Ruta tranquila.')],
        [('running', 2700, '5.60', 151, None)],
    ],
    'current_tuesday': [('walking', 3000, '3.90', None, None)],
    'today': [('running', 840, '2.40', 146, 'Salida corta antes del trabajo.')],
}
CARDIO_TODAY_READY = time(7, 15)


def seed_cardio(db, member, today):
    """11 cardio sessions on Friday 11 December 2026 at noon, written through the models.

    Tuesday of each of the last six complete weeks, Saturday of each of the last three, Tuesday of the
    current week when it is before today, and today at 07:00 when the seed runs at 07:15 or later.
    """
    zone = local_zone(member)
    now = clock.now()
    monday = today - timedelta(days=today.weekday())
    plan = [(monday - timedelta(days=7 * (6 - index)) + timedelta(days=1), 7, entries)
            for index, entries in enumerate(CARDIO_PLAN['tuesday'])]
    plan += [(monday - timedelta(days=7 * (3 - index)) + timedelta(days=5), 10, entries)
             for index, entries in enumerate(CARDIO_PLAN['saturday'])]
    if monday + timedelta(days=1) < today:
        plan.append((monday + timedelta(days=1), 7, CARDIO_PLAN['current_tuesday']))
    if now.astimezone(zone).time() >= CARDIO_TODAY_READY:
        plan.append((today, 7, CARDIO_PLAN['today']))
    for day, hour, entries in plan:
        started = local_at(zone, day, hour)
        session = WorkoutSession(member_id=member.id, routine_id=None, kind='cardio', started_at=started,
                                 finished_at=started + timedelta(seconds=sum(e[1] for e in entries)),
                                 routine_name=default_name(member, started, 'Cardio'))
        db.add(session)
        db.flush()
        for position, (slug, seconds, distance, heart_rate, notes) in enumerate(entries):
            exercise_id = uuid5(NAMESPACE, slug)
            if db.get(Exercise, exercise_id) is None:
                raise RuntimeError(f'Exercise catalog not loaded: missing {slug}')
            db.add(WorkoutCardioEntry(session_id=session.id, position=position, exercise_id=exercise_id,
                                      duration_s=seconds, distance_km=Decimal(distance) if distance else None,
                                      avg_hr=heart_rate, notes=notes))
    db.flush()


def seed_progress(db, member, today):
    """Weight and waist measurements with a believable downward trend, the weekly target of 3 and a
    weight goal whose start is the first seeded weight (the goal API would take the latest one)."""
    last = len(MEASUREMENT_OFFSETS) - 1
    first = None
    for index, offset in enumerate(MEASUREMENT_OFFSETS):
        share = Decimal(index) / Decimal(last)
        weight = WEIGHT_START + (WEIGHT_END - WEIGHT_START) * share + Decimal(WEIGHT_NOISE[index % len(WEIGHT_NOISE)])
        waist = None
        if index % 2 == 0:
            waist = WAIST_START + (WAIST_END - WAIST_START) * share + Decimal(WAIST_NOISE[index % len(WAIST_NOISE)])
        measurement = BodyMeasurement(member_id=member.id, date=today + timedelta(days=offset),
                                      weight_kg=weight.quantize(Decimal('0.1')),
                                      waist_cm=None if waist is None else waist.quantize(Decimal('0.1')),
                                      note='Primera medición del plan.' if index == 0 else None)
        db.add(measurement)
        if index == 0:
            first = measurement
    db.add(BodyGoal(member_id=member.id, weight_kg=GOAL_WEIGHT, start_kg=first.weight_kg, set_on=first.date))
    monday = today - timedelta(days=today.weekday())
    db.add(WeeklySessionTarget(member_id=member.id, sessions_per_week=TARGET_SESSIONS,
                               effective_from=monday - timedelta(days=7 * HISTORY_WEEKS)))
    db.flush()


# Foods: (name, basis, kcal, protein, carbs, fat, fiber, serving_size) per 100 g or ml.
FOODS = [
    ('Pechuga de pollo', 'g', '165', '31', '0', '3.6', '0', None),
    ('Arroz blanco cocido', 'g', '130', '2.7', '28', '0.3', '0.4', None),
    ('Copos de avena', 'g', '372', '13.5', '60', '7', '10', None),
    ('Huevo', 'g', '143', '12.6', '0.7', '9.5', '0', '60'),
    ('Plátano', 'g', '89', '1.1', '23', '0.3', '2.6', '120'),
    ('Leche semidesnatada', 'ml', '46', '3.4', '4.8', '1.6', '0', None),
    ('Yogur griego natural', 'g', '97', '9', '4', '5', '0', '125'),
    ('Aceite de oliva virgen extra', 'ml', '884', '0', '0', '100', '0', None),
    ('Pan integral', 'g', '247', '13', '41', '3.4', '7', '30'),
    ('Salmón', 'g', '208', '20', '0', '13', '0', None),
    ('Brócoli cocido', 'g', '35', '2.4', '7', '0.4', '3.3', None),
    ('Patata cocida', 'g', '87', '1.9', '20', '0.1', '1.8', None),
    ('Lentejas cocidas', 'g', '116', '9', '20', '0.4', '7.9', None),
    ('Almendras', 'g', '579', '21', '22', '50', '12.5', '30'),
    ('Manzana', 'g', '52', '0.3', '14', '0.2', '2.4', '180'),
]
# Recipes: (name, servings, [(food, quantity, unit)]).
RECIPES = [
    ('Bowl de pollo con arroz y brócoli', 2, [('Pechuga de pollo', 300, 'g'), ('Arroz blanco cocido', 300, 'g'),
                                             ('Brócoli cocido', 200, 'g'), ('Aceite de oliva virgen extra', 15, 'ml')]),
    ('Avena con plátano y leche', 1, [('Copos de avena', 60, 'g'), ('Leche semidesnatada', 250, 'ml'),
                                      ('Plátano', 1, 'serving'), ('Almendras', 15, 'g')]),
]
TARGET = dict(kcal=Decimal('2300'), protein=Decimal('150'), carbs=Decimal('250'), fat=Decimal('75'), fiber=Decimal('30'))
# Day templates by meal (Desayuno, Comida, Cena, Snacks); each is a list of variants rotated by day index.
# An item is (food, quantity, unit) or (recipe, servings).
MEAL_PLANS = [
    [[('Avena con plátano y leche', 1)],
     [('Pan integral', 3, 'serving'), ('Huevo', 2, 'serving'), ('Plátano', 1, 'serving')]],
    [[('Bowl de pollo con arroz y brócoli', 1), ('Pan integral', 1, 'serving')],
     [('Salmón', 180, 'g'), ('Patata cocida', 250, 'g'), ('Brócoli cocido', 150, 'g'), ('Aceite de oliva virgen extra', 10, 'ml')],
     [('Lentejas cocidas', 350, 'g'), ('Arroz blanco cocido', 150, 'g'), ('Pechuga de pollo', 150, 'g'),
      ('Aceite de oliva virgen extra', 10, 'ml')]],
    [[('Pechuga de pollo', 200, 'g'), ('Patata cocida', 200, 'g'), ('Brócoli cocido', 150, 'g'), ('Aceite de oliva virgen extra', 10, 'ml')],
     [('Huevo', 3, 'serving'), ('Pan integral', 2, 'serving'), ('Patata cocida', 150, 'g'), ('Aceite de oliva virgen extra', 10, 'ml')]],
    [[('Yogur griego natural', 1, 'serving'), ('Almendras', 1, 'serving'), ('Manzana', 1, 'serving')],
     [('Plátano', 1, 'serving'), ('Yogur griego natural', 1, 'serving')]],
]
MEAL_HOURS = ((8, 30), (14, 0), (21, 0), (17, 30))


def seed_nutrition(db, member, today):
    """Own foods and recipes, a daily target and 28 logged days computed by the app's own calc."""
    zone = local_zone(member)
    now = clock.now()
    foods = {}
    for name, basis, kcal, protein, carbs, fat, fiber, serving in FOODS:
        foods[name] = NutritionFood(member_id=member.id, name=name, basis=basis, kcal=Decimal(kcal),
                                    protein=Decimal(protein), carbs=Decimal(carbs), fat=Decimal(fat),
                                    fiber=Decimal(fiber), serving_size=Decimal(serving) if serving else None,
                                    source='manual')
        db.add(foods[name])
    db.flush()
    recipes = {}
    for name, servings, ingredients in RECIPES:
        recipes[name] = NutritionRecipe(member_id=member.id, name=name, servings=Decimal(servings))
        db.add(recipes[name])
        db.flush()
        for position, (food, quantity, unit) in enumerate(ingredients):
            db.add(NutritionRecipeIngredient(recipe_id=recipes[name].id, food_id=foods[food].id,
                                             position=position, quantity=Decimal(quantity), unit=unit))
        db.flush()
    per_serving = {name: recipe_values(recipe_items(db, recipe), recipe.servings)[2] for name, recipe in recipes.items()}
    meals = [NutritionMeal(member_id=member.id, name=name, position=position) for position, name in enumerate(MEAL_NAMES)]
    db.add_all(meals)
    first = today - timedelta(days=NUTRITION_DAYS - 1)
    db.add(NutritionTarget(member_id=member.id, source='self', effective_from=first, **TARGET))
    db.flush()
    for index in range(NUTRITION_DAYS):
        day = first + timedelta(days=index)
        entries = []
        for meal, variants, (hour, minute) in zip(meals, MEAL_PLANS, MEAL_HOURS):
            for item in variants[index % len(variants)]:
                if item[0] in recipes:
                    recipe = recipes[item[0]]
                    entry = NutritionEntry(member_id=member.id, meal_id=meal.id, recipe_id=recipe.id, date=day,
                                           source='manual', name=recipe.name, unit='serving', quantity=Decimal(item[1]),
                                           serving_size=Decimal(100),
                                           **{'base_' + key: per_serving[item[0]][key] for key in MACROS})
                else:
                    food = foods[item[0]]
                    entry = NutritionEntry(member_id=member.id, meal_id=meal.id, food_id=food.id, date=day,
                                           source='manual', name=food.name, unit=item[2], quantity=Decimal(item[1]),
                                           basis=food.basis, serving_size=food.serving_size,
                                           **{'base_' + key: getattr(food, key) for key in MACROS})
                compute(entry)
                entries.append((entry, local_at(zone, day, hour, minute)))
        for position, (entry, planned) in enumerate(entries):
            entry.created_at = min(planned + timedelta(seconds=position), now - timedelta(seconds=len(entries) - position))
            db.add(entry)
    db.flush()


def seed_professional(db, member, outbox):
    """While the professional flag is on: a demo trainer with an active relation granted training and
    progress, and one pending invitation. Each piece is added only if missing, so a rerun adds nothing.

    Every account uses DEMO_DOMAIN, so ``reset`` removes it. A new pending invitation appends the arguments
    of its email to ``outbox``; the caller sends it once the data is committed.
    """
    if not settings.professional_enabled:
        return
    now = clock.now()
    trainer = db.scalar(select(Member).where(Member.email == TRAINER_EMAIL))
    if trainer is None:
        trainer = Member(email=TRAINER_EMAIL, password_hash=hash_password(DEMO_PASSWORD), email_verified_at=now,
                         display_name=TRAINER_NAME, account_type='professional', specialty='trainer')
        db.add(trainer)
        db.flush()
    if db.scalar(select(ProRelation.id).where(ProRelation.member_id == member.id, ProRelation.professional_id == trainer.id)) is None:
        accepted = ProInvitation(member_id=member.id, email=TRAINER_EMAIL, scopes=TRAINER_SCOPES, status='accepted',
                                 token_hash=tokens.hash_token(pro_service.new_token()), created_at=now,
                                 expires_at=now + timedelta(days=pro_rules.INVITATION_DAYS), resolved_at=now,
                                 professional_id=trainer.id)
        db.add(accepted)
        db.flush()
        relation = ProRelation(member_id=member.id, professional_id=trainer.id, invitation_id=accepted.id,
                               status='active', started_at=now)
        db.add(relation)
        db.flush()
        db.add_all(ProGrant(relation_id=relation.id, scope=scope) for scope in TRAINER_SCOPES)
        pro_service.record_event(db, member.id, 'invitation_accepted', TRAINER_NAME, trainer.id)
    if db.scalar(select(ProInvitation.id).where(ProInvitation.member_id == member.id, ProInvitation.email == PENDING_EMAIL,
                                                 ProInvitation.status == 'pending')) is None:
        token = pro_service.new_token()
        pending = ProInvitation(member_id=member.id, email=PENDING_EMAIL, scopes=PENDING_SCOPES, status='pending',
                                token_hash=tokens.hash_token(token), created_at=now,
                                expires_at=now + timedelta(days=pro_rules.INVITATION_DAYS))
        db.add(pending)
        pro_service.record_event(db, member.id, 'invitation_created', PENDING_EMAIL)
        db.flush()
        outbox.append((PENDING_EMAIL, member.display_name, token, clock.aware(pending.expires_at)))


def seed(db, today=None, outbox=None):
    """Create the demo member and its data unless it already exists. Returns True if created.

    With the professional flag on the demo trainer, its relation and the pending invitation are completed
    either way; the emails still to send are appended to ``outbox``.
    """
    outbox = [] if outbox is None else outbox
    existing = db.scalar(select(Member).where(Member.email == DEMO_EMAIL))
    if existing:
        seed_professional(db, existing, outbox)
        return False
    member = seed_member(db)
    # "Today" is the member's local date (Europe/Madrid by default), like the app's nutrition day.
    today = today or clock.now().astimezone(local_zone(member)).date()
    seed_routines(db, member, today)
    seed_history(db, member, today)
    seed_cardio(db, member, today)
    seed_progress(db, member, today)
    seed_nutrition(db, member, today)
    seed_professional(db, member, outbox)
    return True


def reset(db):
    """Delete the members of DEMO_DOMAIN and everything they own. Returns how many members.

    Child-to-parent order (cardio entries have no member_id: they go before their sessions). When a table with a member_id is added to the models, add it here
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
    relations = select(ProRelation.id).where(ProRelation.member_id.in_(ids) | ProRelation.professional_id.in_(ids))
    for statement in (
        delete(ProAuditEvent).where(ProAuditEvent.member_id.in_(ids) | ProAuditEvent.professional_id.in_(ids)),
        delete(ProGrant).where(ProGrant.relation_id.in_(relations)),
        delete(ProRelation).where(ProRelation.member_id.in_(ids) | ProRelation.professional_id.in_(ids)),
        delete(ProInvitation).where(ProInvitation.member_id.in_(ids) | ProInvitation.professional_id.in_(ids)),
        delete(AiAction).where(AiAction.conversation_id.in_(conversations)),
        delete(AiMessage).where(AiMessage.conversation_id.in_(conversations)),
        delete(AiConversation).where(AiConversation.member_id.in_(ids)),
        delete(BodyGoal).where(BodyGoal.member_id.in_(ids)),
        delete(BodyMeasurement).where(BodyMeasurement.member_id.in_(ids)),
        delete(Notification).where(Notification.member_id.in_(ids) | Notification.actor_id.in_(ids)),
        delete(CommunityReport).where(CommunityReport.reporter_id.in_(ids) | CommunityReport.reported_id.in_(ids)),
        delete(CommunityBlock).where(CommunityBlock.blocker_id.in_(ids) | CommunityBlock.blocked_id.in_(ids)),
        delete(FriendRequest).where(FriendRequest.sender_id.in_(ids) | FriendRequest.recipient_id.in_(ids)),
        delete(Friendship).where(Friendship.member_low_id.in_(ids) | Friendship.member_high_id.in_(ids)),
        delete(CommunityProfile).where(CommunityProfile.member_id.in_(ids)),
        delete(WeeklySessionTarget).where(WeeklySessionTarget.member_id.in_(ids)),
        delete(NutritionEntry).where(NutritionEntry.member_id.in_(ids)),
        delete(NutritionMeal).where(NutritionMeal.member_id.in_(ids)),
        delete(NutritionTarget).where(NutritionTarget.member_id.in_(ids)),
        delete(NutritionRecipeIngredient).where(NutritionRecipeIngredient.recipe_id.in_(recipes)),
        delete(NutritionRecipe).where(NutritionRecipe.member_id.in_(ids)),
        delete(NutritionFood).where(NutritionFood.member_id.in_(ids)),
        delete(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id.in_(workout_exercises)),
        delete(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id.in_(workouts)),
        delete(WorkoutCardioEntry).where(WorkoutCardioEntry.session_id.in_(workouts)),
        delete(WorkoutSession).where(WorkoutSession.member_id.in_(ids)),
        delete(RoutineExercise).where(RoutineExercise.routine_id.in_(routines)),
        delete(Routine).where(Routine.member_id.in_(ids)),
        delete(Exercise).where(Exercise.member_id.in_(ids)),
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
            outbox = []
            print('Demo member created.' if seed(db, outbox=outbox) else 'Demo member already present; nothing changed.')
            db.commit()
        except Exception:
            db.rollback()
            raise
    if outbox:
        from app.mail import get_mailer
        for recipient, name, token, expires_at in outbox:
            try:
                get_mailer().send_invitation(recipient, name, token, expires_at)
            except Exception as error:  # the mail catcher may be down; the seeded data stays
                print(f'Invitation email to {recipient} not sent: {error}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
