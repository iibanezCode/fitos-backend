import uuid
from decimal import Decimal
from sqlalchemy import (JSON, String, Text, Date, DateTime, ForeignKey, Uuid, Integer,
                        Numeric, Boolean, Index, false, func, text)
from app.name_key import name_key
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from app import clock

class Base(DeclarativeBase):
    pass

class Member(Base):
    __tablename__ = 'members'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    email_verified_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default='Europe/Madrid', server_default='Europe/Madrid')
    units: Mapped[str] = mapped_column(String(2), default='kg', server_default='kg')
    theme: Mapped[str] = mapped_column(String(8), default='light', server_default='light')
    account_type: Mapped[str] = mapped_column(String(16), default='member', server_default='member')
    specialty: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=clock.now)

class Session(Base):
    __tablename__ = 'sessions'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=clock.now)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=clock.now)
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device: Mapped[str | None] = mapped_column(String(255), nullable=True)

class EmailToken(Base):
    __tablename__ = 'email_tokens'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), index=True)
    purpose: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=clock.now)


class Exercise(Base):
    __tablename__ = 'exercises'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    slug: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    muscle_group: Mapped[str | None] = mapped_column(String(32), nullable=True)
    equipment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id', name='fk_exercises_member_id'), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default='strength', server_default='strength')
    name_key: Mapped[str] = mapped_column(String(255), nullable=False,
                                          default=lambda ctx: name_key(ctx.get_current_parameters()['name']))
    archived_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        Index('uq_exercises_catalog_name_key', 'name_key', unique=True,
              sqlite_where=text('member_id IS NULL'), postgresql_where=text('member_id IS NULL')),
        Index('uq_exercises_member_name_key', 'member_id', 'name_key', unique=True,
              sqlite_where=text('member_id IS NOT NULL'), postgresql_where=text('member_id IS NOT NULL')),
    )


class Routine(Base):
    __tablename__ = 'routines'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default='strength', server_default='strength')
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    archived_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RoutineExercise(Base):
    __tablename__ = 'routine_exercises'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    routine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('routines.id'), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    exercise_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('exercises.id'), nullable=False, index=True)
    target_sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    __table_args__ = (Index('ix_routine_exercises_position', 'routine_id', 'position', unique=True),)


class WorkoutSession(Base):
    __tablename__ = 'workout_sessions'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    routine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('routines.id'), nullable=True, index=True)
    routine_name: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    finished_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default='strength', server_default='strength')
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default='1')
    draft_of: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    __table_args__ = (Index('uq_workout_sessions_draft_of', 'draft_of', unique=True),)


class WorkoutSessionExercise(Base):
    __tablename__ = 'workout_session_exercises'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workout_sessions.id'), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    exercise_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('exercises.id'), nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


class WorkoutCardioEntry(Base):
    __tablename__ = 'workout_cardio_entries'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workout_sessions.id'), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    exercise_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('exercises.id'), nullable=False, index=True)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    target_duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_distance_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    running_since: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (Index('uq_workout_cardio_entries_position', 'session_id', 'position', unique=True),)


class WorkoutSessionSet(Base):
    __tablename__ = 'workout_session_sets'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_exercise_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workout_session_exercises.id'), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    target_reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(7, 2), nullable=True)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default='false')


class NutritionFood(Base):
    __tablename__ = 'nutrition_foods'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    basis: Mapped[str] = mapped_column(String(2), nullable=False)
    kcal: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    protein: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    carbs: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fat: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fiber: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    serving_size: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default='manual')
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    barcode: Mapped[str | None] = mapped_column(String(14), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('uq_nutrition_foods_member_barcode', 'member_id', 'barcode', unique=True,
                            sqlite_where=text('barcode IS NOT NULL'), postgresql_where=text('barcode IS NOT NULL')),)


class NutritionRecipe(Base):
    __tablename__ = 'nutrition_recipes'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    servings: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('uq_nutrition_recipes_member_name_ci', 'member_id', func.lower(name), unique=True),)


class NutritionRecipeIngredient(Base):
    __tablename__ = 'nutrition_recipe_ingredients'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    recipe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('nutrition_recipes.id', ondelete='CASCADE'), nullable=False, index=True)
    food_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('nutrition_foods.id'), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(7), nullable=False)
    __table_args__ = (Index('uq_nutrition_recipe_ingredients_food', 'recipe_id', 'food_id', unique=True),
                      Index('uq_nutrition_recipe_ingredients_position', 'recipe_id', 'position', unique=True))


class NutritionMeal(Base):
    __tablename__ = 'nutrition_meals'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    __table_args__ = (Index('uq_nutrition_meals_member_position', 'member_id', 'position', unique=True),)


class NutritionTarget(Base):
    __tablename__ = 'nutrition_targets'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    kcal: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    protein: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    carbs: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fat: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fiber: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default='self')
    effective_from: Mapped[object] = mapped_column(Date, nullable=False)
    effective_to: Mapped[object | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('uq_nutrition_targets_member_from', 'member_id', 'effective_from', unique=True),)


class NutritionEntry(Base):
    __tablename__ = 'nutrition_entries'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    meal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('nutrition_meals.id'), nullable=False)
    food_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('nutrition_foods.id', ondelete='SET NULL'), nullable=True)
    recipe_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('nutrition_recipes.id', ondelete='SET NULL'), nullable=True)
    date: Mapped[object] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(7), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    kcal: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    protein: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    carbs: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fat: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    fiber: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    basis: Mapped[str | None] = mapped_column(String(2), nullable=True)
    serving_size: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    base_kcal: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    base_protein: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    base_carbs: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    base_fat: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    base_fiber: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('ix_nutrition_entries_member_date', 'member_id', 'date'), Index('ix_nutrition_entries_meal_id', 'meal_id'), Index('ix_nutrition_entries_recipe_id', 'recipe_id'))


class AiConversation(Base):
    __tablename__ = 'ai_conversations'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey('members.id', ondelete='CASCADE'), nullable=False)
    title: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_message_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('ix_ai_conversations_member_last_message', 'member_id', 'last_message_at'),)


class AiMessage(Base):
    __tablename__ = 'ai_messages'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey('ai_conversations.id', ondelete='CASCADE'), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    range_from: Mapped[object | None] = mapped_column(Date, nullable=True)
    range_to: Mapped[object | None] = mapped_column(Date, nullable=True)
    facts: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    refusal: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('ix_ai_messages_conversation_position', 'conversation_id', 'position', unique=True),)


class AiAction(Base):
    __tablename__ = 'ai_actions'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey('ai_conversations.id', ondelete='CASCADE'), nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey('ai_messages.id', ondelete='CASCADE'), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending', server_default='pending')
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    __table_args__ = (Index('uq_ai_actions_message_id', 'message_id', unique=True),
                      Index('ix_ai_actions_conversation_id', 'conversation_id'))


class AiExpiryAudit(Base):
    __tablename__ = 'ai_expiry_audit'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    expired_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    code: Mapped[str] = mapped_column(String(32), nullable=False)


class BodyMeasurement(Base):
    __tablename__ = 'body_measurements'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    date: Mapped[object] = mapped_column(Date, nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(4, 1), nullable=False)
    waist_cm: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False,
                                               default=clock.now, onupdate=clock.now)
    __table_args__ = (Index('uq_body_measurements_member_date', 'member_id', 'date', unique=True),)


class BodyGoal(Base):
    """The member's one weight goal; start_kg and set_on are kept when the goal changes."""
    __tablename__ = 'body_goals'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(4, 1), nullable=False)
    start_kg: Mapped[Decimal] = mapped_column(Numeric(4, 1), nullable=False)
    set_on: Mapped[object] = mapped_column(Date, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False,
                                               default=clock.now, onupdate=clock.now)
    __table_args__ = (Index('uq_body_goals_member_id', 'member_id', unique=True),)


class WeeklySessionTarget(Base):
    __tablename__ = 'weekly_session_targets'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    effective_from: Mapped[object] = mapped_column(Date, nullable=False)
    sessions_per_week: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False,
                                               default=clock.now, onupdate=clock.now)
    __table_args__ = (Index('uq_weekly_session_targets_member_week', 'member_id', 'effective_from',
                            unique=True),)


class CommunityProfile(Base):
    __tablename__ = 'community_profiles'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    pseudonym: Mapped[str] = mapped_column(String(32), nullable=False)
    handle: Mapped[str | None] = mapped_column(String(30), nullable=True)
    handle_changed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bio: Mapped[str | None] = mapped_column(String(160), nullable=True)
    vis_display_name: Mapped[str] = mapped_column(String(8), nullable=False, default='private', server_default='private')
    vis_bio: Mapped[str] = mapped_column(String(8), nullable=False, default='private', server_default='private')
    vis_streak: Mapped[str] = mapped_column(String(8), nullable=False, default='private', server_default='private')
    vis_weekly_sessions: Mapped[str] = mapped_column(String(8), nullable=False, default='private', server_default='private')
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False,
                                               default=clock.now, onupdate=clock.now)
    __table_args__ = (Index('uq_community_profiles_member', 'member_id', unique=True),
                      Index('uq_community_profiles_handle', 'handle', unique=True))


class CommunityAuditEvent(Base):
    __tablename__ = 'community_audit_events'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    actor: Mapped[str] = mapped_column(String(32), nullable=False)
    target: Mapped[str | None] = mapped_column(String(32), nullable=True)


class FriendRequest(Base):
    __tablename__ = 'friend_requests'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    recipient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        Index('ix_friend_requests_sender_created', 'sender_id', 'created_at'),
        Index('ix_friend_requests_recipient', 'recipient_id', 'status'),
        Index('uq_friend_requests_pending', 'sender_id', 'recipient_id', unique=True,
              sqlite_where=text("status = 'pending'"), postgresql_where=text("status = 'pending'")),
    )


class Friendship(Base):
    __tablename__ = 'friendships'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_low_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    member_high_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    since: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        Index('uq_friendships_pair', 'member_low_id', 'member_high_id', unique=True),
        Index('ix_friendships_high', 'member_high_id'),
    )


class CommunityReport(Base):
    __tablename__ = 'community_reports'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    reported_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    reported_handle: Mapped[str | None] = mapped_column(String(30), nullable=True)
    reason: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    state: Mapped[str] = mapped_column(String(10), nullable=False, default='open', server_default='open')
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    operator_emailed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    __table_args__ = (
        Index('ix_community_reports_reporter_created', 'reporter_id', 'created_at'),
        Index('ix_community_reports_pair_state', 'reporter_id', 'reported_id', 'state'),
        Index('ix_community_reports_created', 'created_at'),
    )


class CommunityBlock(Base):
    __tablename__ = 'community_blocks'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    blocker_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    blocked_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        Index('uq_community_blocks_pair', 'blocker_id', 'blocked_id', unique=True),
        Index('ix_community_blocks_blocked', 'blocked_id'),
    )


class Notification(Base):
    __tablename__ = 'notifications'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    group_name: Mapped[str] = mapped_column(String(16), nullable=False)
    request_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        Index('ix_notifications_member_created', 'member_id', 'created_at'),
        Index('ix_notifications_actor', 'actor_id'),
    )


class OffProductCache(Base):
    """Public Open Food Facts products shared by all members; holds no member data."""
    __tablename__ = 'off_product_cache'
    code: Mapped[str] = mapped_column(String(14), primary_key=True)
    product: Mapped[dict] = mapped_column(JSON, nullable=False)
    fetched_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)


class ProInvitation(Base):
    """A member's invitation to a professional; the token is kept only as a hash."""
    __tablename__ = 'pro_invitations'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending')
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    professional_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    __table_args__ = (
        Index('uq_pro_invitations_pending', 'member_id', 'email', unique=True,
              sqlite_where=text("status = 'pending'"), postgresql_where=text("status = 'pending'")),
    )


class ProRelation(Base):
    __tablename__ = 'pro_relations'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    invitation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('pro_invitations.id'), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='active')
    started_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
    ended_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    __table_args__ = (
        Index('uq_pro_relations_active', 'member_id', 'professional_id', unique=True,
              sqlite_where=text("status = 'active'"), postgresql_where=text("status = 'active'")),
    )


class ProGrant(Base):
    __tablename__ = 'pro_grants'
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    relation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('pro_relations.id'), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    __table_args__ = (Index('uq_pro_grants_relation_scope', 'relation_id', 'scope', unique=True),)


class ProAuditEvent(Base):
    """What the member can see of the collaboration: never a health value."""
    __tablename__ = 'pro_audit_events'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('members.id'), nullable=False, index=True)
    professional_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    professional_name: Mapped[str] = mapped_column(String(320), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    scope: Mapped[str | None] = mapped_column(String(64), nullable=True)
    at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, default=clock.now)
