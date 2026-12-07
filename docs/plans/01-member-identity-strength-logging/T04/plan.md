# T04 fitos-backend: Exercise catalog seed and routines

## Audit

Base `1d5cf2c` (the `develop` integration of T02, T03 and T09) carries
`app/auth`, `app/security`, `app/me`, the `members`, `sessions` (authentication
sessions) and `email_tokens` tables and Alembic revisions `0001_identity` and
`0002_profile`. `app/main.py` includes the auth and `/api/me` routers;
`app/errors.py` maps `ApiError`, request validation (`422 invalid_request`) and
HTTP errors to `{error: {code}}`. `tests/conftest.py` builds a SQLite engine with
`Base.metadata.create_all` (migrations do not run in the suite), a `client` with
an allowed `Origin`, a fake clock and an outbox; `tests/test_acc_profile.py`
shows the `signed_in` and `X-CSRF-Token` helpers. `csrf_dependency` already
requires the origin and the double-submit header on every mutating request of a
signed-in member. There is no catalog, routine or workout table, no
`/api/exercises` or `/api/routines` route, and `contracts/` only vendors
`auth-api` and `profile-api`.

Contract `routines-api` (frozen, revision `b8d757e`) defines `GET /exercises?q=`,
`GET|POST /routines`, `GET|PUT /routines/{id}` under `/api`, all authenticated.
It fixes `{id, slug, name}` for exercises (no muscle group or equipment),
`{id, name, exercise_count, last_performed_at | null}` for the list ordered by most
recently performed and then name, `201` on create, `422` for an invalid body and
`404` for a missing or foreign routine, and no delete, archive or duplicate.
`session-api` (same revision) says a session belongs to the member and its last
time comes from the latest non-deleted finished session, which this plan reuses
for `last_performed_at`.

The task covers RTN-001 to RTN-008, all Backend/Automated. Web T04 owns RTN-009
and RTN-010 and the screens. The seeded catalog depends on decisions D11 (about
60 strength exercises, Spanish names, English slug, muscle group and equipment
stored but hidden; the product owner reviews the list before the migration) and
D22 (search ignores letter case only). D23 says a started session has one
pending set per target set with target reps and an empty load; T05 owns starting
and the draft, but RTN-006 and RTN-008 need the stored shape and the copy from a
routine, so this task owns that part (Decision 2).

The proposal was re-frozen at `eaa9178`; T04/fitos-backend is derived-affected
through T03 only. This plan is built on that revision, on base `1d5cf2c` and on
the integrated T03 commit. No infrastructure change is needed: the runtime image
already migrates before serving.

## Decisions

1. **Layout.** New packages `app/catalog` (`seed.py`, `schemas.py`, `router.py`)
   and `app/routines` (`schemas.py`, `service.py`, `snapshot.py`, `router.py`).
   Both routers use prefix `/api` with `dependencies=[Depends(csrf_dependency)]`,
   so reads are unaffected and writes need the origin and the double-submit
   header, exactly like `/api/me`. Every route depends on `current_member`, so
   an anonymous call is `401 unauthenticated`. Routers are included in
   `app/main.py` after `me_router`. `/api/auth` and `/api/me` are not changed.
2. **Workout-session tables belong here (scope call).** RTN-006 needs a finished
   session that keeps its exercises and sets, and RTN-008 needs
   `last_performed_at`, but no session storage exists before T05. This task adds
   the minimum storage and the copy, and no session route: `workout_sessions`
   (`id`, `member_id`, `routine_id`, `routine_name`, `started_at`, `finished_at`
   null, `deleted_at` null), `workout_session_exercises` (`position`,
   `exercise_id`, `notes`) and `workout_session_sets` (`position`, `target_reps`,
   `weight_kg` null, `reps` null, `completed` default false). Drafts, versions
   and every `/sessions` route stay with T05 and T06, which add their own columns
   by new revisions. `deleted_at` is created now because `last_performed_at`
   must ignore deleted sessions and T07 adds the delete route on top of it.
   `snapshot.start_from_routine(db, member, routine, now)` copies the routine
   name, its exercises in order and one pending set per target set (target reps,
   empty load, per D23) into those tables and returns the new session. Nothing in
   this task calls it outside tests; T05 reuses it. **confirm**: if the product
   owner prefers T05 to own these tables, RTN-006 and RTN-008 would need a
   proposal review to move or to use a different fixture.
3. **Seed source and migration copy.** `app/catalog/seed.py` holds the reviewed
   list as `SEED` (`slug`, `name`, `muscle_group`, `equipment`) and a
   `load(db)` helper. The Alembic revision embeds its own frozen copy of the list
   instead of importing the module, so later edits of the module cannot rewrite
   history. Ids are `uuid5(NAMESPACE, slug)` with a fixed namespace constant
   repeated in both places, so every environment, the web and later tasks see the
   same id for the same slug. The suite builds tables with `create_all`, so the
   tests call `seed.load(db)` in a fixture, and
   `test_catalog_migration_seed_matches_the_seed_module` proves the migration copy
   and the module agree.
4. **Search.** `GET /api/exercises?q=` loads the catalog ordered by name and
   filters in Python: `q.strip().casefold()` must be a substring of
   `name.casefold()`, so case is ignored but accents are not (D22). A missing or
   blank `q` returns the whole catalog. This does not depend on the database
   collation (SQLite `lower` only folds ASCII, PostgreSQL folds Unicode) and the
   catalog is about 60 rows. The response model has only `id`, `slug` and `name`.
5. **Routine shape.** Request: `{name, notes?, exercises: [{exercise_id,
   target_sets, target_reps, notes?}]}`. The name is trimmed and must not be
   blank; `exercises` has 1 to 40 items; `target_sets` is an integer 1 to 20 and
   `target_reps` an integer 1 to 100; notes are optional strings (routine up to
   2000, exercise up to 500). A schema violation is the existing
   `422 invalid_request`; an `exercise_id` not in the catalog is
   `422 unknown_exercise`. The ranges are plan-level limits the contract leaves
   open. **confirm**. The same exercise may appear twice in a routine, because
   the contract does not forbid it.
6. **Routine response.** `{id, name, notes, exercises: [{exercise_id, slug, name,
   target_sets, target_reps, notes}]}` in stored order. `slug` and `name` are
   additive fields that spare the editor a second lookup; the contract names
   `{routine}` without listing its fields, so no contract field is removed or
   renamed. Web T04 reads the OpenAPI document, which this repo owns.
7. **Ownership and `PUT`.** Every routine query filters by the signed-in
   member's id, so another member's routine is `404 not_found` on `GET` and `PUT`
   alike, never `403`. `PUT` validates first, then in one transaction updates the
   name and notes and replaces the routine's exercise rows, renumbering
   `position` from 0, and answers `200` with the routine. A failed validation
   changes nothing. Routines are never deleted, archived or duplicated, and no
   such route exists.
8. **Last performed and ordering.** `last_performed_at` is the greatest
   `finished_at` among the routine's rows in `workout_sessions` with
   `finished_at` not null and `deleted_at` null, or null. `GET /routines` loads the
   member's routines with that value and `exercise_count`, and sorts in Python:
   performed routines first by `last_performed_at` descending, then routines
   never performed by `name.casefold()`; routines with equal timestamps also fall
   back to name. A routine edit does not touch any session row. Timestamps are
   returned as ISO 8601 with offset.
9. **Portability.** One revision `0003_catalog_routines` using plain
   `create_table`, foreign keys and indexes, with no check constraints, no
   database enums and no PostgreSQL-only types, so the same revision runs on
   PostgreSQL and on SQLite. Uniqueness of `exercises.slug` and `exercises.name`
   is a unique index; `routine_exercises` has a unique index on
   `(routine_id, position)`. The weight is `Numeric(7, 2)` in kilograms (the
   contracts store kg; `units` is presentation only).
10. **Seed review gate.** D11 requires the product owner to review the list
    before the migration. The implementation uses the list below as written;
    it must not be integrated until the owner confirms or amends it, and an
    amendment changes only `seed.py` and the migration copy, not the plan
    structure. **confirm**.

### Draft seed (60 exercises, `slug · Spanish name · muscle · equipment`)

Pecho: bench-press · Press banca · chest · barbell; incline-bench-press · Press
banca inclinado · chest · barbell; decline-bench-press · Press banca declinado ·
chest · barbell; dumbbell-bench-press · Press con mancuernas · chest · dumbbell;
incline-dumbbell-press · Press inclinado con mancuernas · chest · dumbbell;
dumbbell-fly · Aperturas con mancuernas · chest · dumbbell; cable-crossover ·
Cruce de poleas · chest · cable; chest-dip · Fondos en paralelas · chest ·
bodyweight; push-up · Flexiones · chest · bodyweight; machine-chest-press · Press
de pecho en máquina · chest · machine; pec-deck · Aperturas en máquina · chest ·
machine.

Espalda: deadlift · Peso muerto · back · barbell; barbell-row · Remo con barra ·
back · barbell; dumbbell-row · Remo con mancuerna · back · dumbbell;
seated-cable-row · Remo en polea baja · back · cable; lat-pulldown · Jalón al
pecho · back · cable; pull-up · Dominadas · back · bodyweight; chin-up ·
Dominadas supinas · back · bodyweight; t-bar-row · Remo en barra T · back ·
barbell; straight-arm-pulldown · Pullover en polea · back · cable; inverted-row ·
Remo invertido · back · bodyweight.

Hombros: overhead-press · Press militar · shoulders · barbell;
dumbbell-shoulder-press · Press de hombros con mancuernas · shoulders · dumbbell;
arnold-press · Press Arnold · shoulders · dumbbell;
lateral-raise · Elevaciones laterales · shoulders · dumbbell; front-raise ·
Elevaciones frontales · shoulders · dumbbell; rear-delt-fly · Pájaros · shoulders
· dumbbell; face-pull · Face pull · shoulders · cable; upright-row · Remo al
mentón · shoulders · barbell; shrug · Encogimientos de hombros · traps · dumbbell.

Bíceps: barbell-curl · Curl con barra · biceps · barbell; dumbbell-curl · Curl con
mancuernas · biceps · dumbbell; hammer-curl · Curl martillo · biceps · dumbbell;
preacher-curl · Curl predicador · biceps · barbell; cable-curl · Curl en polea ·
biceps · cable.

Tríceps: overhead-triceps-extension · Extensión de tríceps · triceps · dumbbell;
skull-crusher · Press francés · triceps · barbell; close-grip-bench-press · Press
banca agarre cerrado · triceps · barbell; triceps-pushdown · Jalón de tríceps en
polea · triceps · cable; bench-dip · Fondos en banco · triceps · bodyweight.

Piernas y glúteos: back-squat · Sentadilla trasera · quads · barbell; front-squat
· Sentadilla frontal · quads · barbell; goblet-squat · Sentadilla goblet · quads ·
dumbbell; hack-squat · Sentadilla hack · quads · machine; leg-press · Prensa de
piernas · quads · machine; romanian-deadlift · Peso muerto rumano · hamstrings ·
barbell; lunge · Zancadas · quads · dumbbell; bulgarian-split-squat · Sentadilla
búlgara · quads · dumbbell; leg-extension · Extensión de cuádriceps · quads ·
machine; leg-curl · Curl femoral · hamstrings · machine; hip-thrust · Hip thrust
· glutes · barbell; glute-bridge · Puente de glúteos · glutes · bodyweight;
good-morning · Buenos días · hamstrings · barbell; standing-calf-raise ·
Elevación de gemelos de pie · calves · machine; seated-calf-raise · Elevación de
gemelos sentado · calves · machine.

Core: plank · Plancha · core · bodyweight; cable-crunch · Crunch en polea · core ·
cable; hanging-leg-raise · Elevación de piernas colgado · core · bodyweight;
ab-wheel · Rueda abdominal · core · bodyweight; farmer-walk · Paseo del granjero ·
core · dumbbell.

## Impact

New packages `app/catalog` and `app/routines`, six new tables and models, one new
revision `0003_catalog_routines`, `app/main.py` including two routers, new
`contracts/routines-api.md` and a `contracts.lock` entry, and new tests. Existing
routes, models, migrations and `csrf` behavior do not change. OpenAPI gains
`/api/exercises`, `/api/routines` and `/api/routines/{routine_id}`. Web T04
consumes the contract and Decisions 4 to 6; T05 and T06 reuse the workout tables
and `snapshot.start_from_routine` (Decision 2); T07 builds on `deleted_at`.
`fitos-infra` and the Dockerfile are untouched.

## Regression

The whole existing suite must keep passing: `test_health`, `test_migrations`
(`0001` and `0002` cases), `test_security`, `test_mailer`, all `test_auth_*`
and the AUT and ACC points. Because `Base.metadata.create_all` now also creates
the new tables, the fixtures must still start with an empty catalog (the seed
fixture is opt-in). The migration must remain reversible from `head` to `base`,
and `/api/health` must keep working without a database.

## Persisted data

Phase `schema` changes stored data. Before it, the database is at
`0002_profile`: `members`, `sessions` (authentication) and `email_tokens` rows
exist and no catalog, routine or workout table exists. The revision creates six
tables and inserts the seed rows into `exercises`; no existing row is read,
rewritten or deleted, and no existing column changes. Rollback drops the six tables
and with them the seeded exercises and any routine or workout data created
since; the 0001 and 0002 tables are left intact.

`test_catalog_migration_keeps_existing_members_and_seeds_the_catalog` upgrades to
`0002_profile`, inserts a member and an authentication session, upgrades to
`head`, and checks that the member and session survive unchanged, that the
catalog has the expected number of rows with unique slugs, and that the five
other new tables exist and are empty. `test_catalog_migration_seed_matches_the_seed_module`
compares the migrated rows with `seed.SEED`. `test_catalog_migration_downgrade_and_upgrade`
checks that the downgrade to `0002_profile` removes the six tables and keeps the
member, and that a second upgrade seeds again. As in T02 and T03, the migration
runs on SQLite only; PostgreSQL is not executed in the suite, and the revision
sticks to portable SQL (Decision 9).

## Verification parts

Each case has one automated test in this repo, using the names and classname
the frozen proposal already records (`tests.test_rtn`). Web parts and manual
validation belong to delivery.

| Case | Test | Contribution |
| --- | --- | --- |
| RTN-001 | `test_search_matches_the_spanish_name_ignoring_case`: `q=press` | the result includes Press banca |
| RTN-002 | `test_search_does_not_ignore_accents`: `q=triceps` and `q=tríceps` | the unaccented search omits Extensión de tríceps, the accented search returns it |
| RTN-003 | `test_the_seed_has_unique_slugs_and_hides_muscle_and_equipment`: `GET /exercises` | slugs are unique, the count is about 60, and no item has a key other than `id`, `slug` and `name` |
| RTN-004 | `test_a_member_creates_a_routine`: `POST /routines` with three exercises | 201 and a routine in the same order, readable with `GET /routines/{id}` |
| RTN-005 | `test_a_routine_needs_an_exercise`: `POST` with an empty list | 422 and no routine stored |
| RTN-006 | `test_editing_a_routine_does_not_change_a_finished_session`: start a session from the routine, finish it, `PUT` an edit | the finished session keeps its exercises and sets and a new session starts from the edited routine |
| RTN-007 | `test_another_member_s_routine_is_not_found`: second member `GET` and `PUT` | 404 `not_found` for both |
| RTN-008 | `test_routines_are_ordered_by_last_performed_then_name`: three performed and two never performed routines | most recently performed first, then the rest by name |

## Phase schema

Add the six models to `app/models.py` (`Exercise`, `Routine`, `RoutineExercise`,
`WorkoutSession`, `WorkoutSessionExercise`, `WorkoutSessionSet`, using the
existing style with `Uuid` keys, `clock.now` defaults and indexes on foreign keys)
and write `alembic/versions/0003_catalog_routines.py` with the frozen seed copy
and the `uuid5` ids (Decisions 2, 3 and 9). Create `app/catalog/seed.py` with
`SEED`, the namespace constant and `load(db)`, and `app/catalog/__init__.py`.
`tests/test_migrations.py` gains the three tests above using the existing
`tmp_path` plus `settings.database_url` pattern. After this phase the ORM and
the migrated schema agree, so the fixtures' `create_all` builds the same tables.
Limit: PostgreSQL is not executed here, and the seed list is subject to the
owner review in Decision 10.

## Phase catalog

Create `app/catalog/schemas.py` (`ExerciseResponse` with `id`, `slug`, `name`) and
`app/catalog/router.py` with `GET /api/exercises` (Decision 4), include it in
`app/main.py`, and add to `tests/conftest.py` a `seeded` fixture that loads the
seed into the test engine; the default engine stays empty. `tests/test_rtn.py`
starts here with a `signed_in` helper (as in `test_acc_profile`) and the tests
for RTN-001, RTN-002 and RTN-003, plus
`test_requests_without_a_session_are_unauthenticated` (401 on every new route,
added to as the routes appear). Limits: the picker's debounce and rendering are
web-side; accents are deliberately not folded (D22).

## Phase routines

Create `app/routines` with `schemas.py` (request and response models per Decisions
5 and 6, with a validator that trims the name), `service.py` (member-scoped
load, create, replace and list) and `router.py` (`POST /api/routines`,
`GET /api/routines`, `GET /api/routines/{routine_id}`, `PUT
/api/routines/{routine_id}`; Decision 7), and include the router in `app/main.py`.
`GET /routines` in this phase already returns `last_performed_at` through the
function of the next phase; until then it returns null for every routine.
Tests: RTN-004, RTN-005, RTN-007, plus
`test_a_routine_rejects_unknown_exercises_and_invalid_targets` (unknown id
`422 unknown_exercise`, `target_sets` 0 and `target_reps` 101 `422`, blank name
`422`, none persisted), `test_editing_a_routine_replaces_its_exercises_in_order`
(`PUT` reorders, removes and adds, and the next read matches; positions are
contiguous) and `test_routine_writes_need_the_csrf_header` (403 without the
header, 201 and 200 with it). Limit: the contract leaves `{routine}` fields open,
so the extra `slug` and `name` per exercise (Decision 6) are the only additions.

## Phase performed

Create `app/routines/snapshot.py` with `start_from_routine` (Decision 2) and a
`last_performed(db, routine_ids)` helper in `service.py` implementing Decision
8 with one grouped query; `GET /routines` uses it, and the list sorts as
Decision 8 describes. Tests build sessions through the helper and set
`finished_at` and `deleted_at` directly, because no session route exists yet:
RTN-006 (finished session unchanged after a `PUT`, next snapshot reflects the
edit, per-set rows still carry target reps and no load), RTN-008 (ordering with
performed, never performed and equal timestamps, using the fake clock) and
`test_a_deleted_session_does_not_count_as_performed` (a deleted or unfinished
session leaves `last_performed_at` null or at the previous value). Limit: the
shape of started drafts beyond the D23 sets, versions and the `/sessions` routes
are T05 and T06 scope and are not tested here.

## Phase contract

Copy `contracts/routines-api.md` from `fitos-docs` at `b8d757e` into
`contracts/` byte for byte and add its entry (revision `b8d757e`, sha256
`991362a0a495aa2442ff1d2ff284a3cdf041256654646100344ab0aefa5d12e5`) to
`contracts.lock`, as `auth-api` and `profile-api` already are. Add
`tests/test_rtn_openapi.py` with
`test_openapi_describes_every_catalog_and_routine_route`, which checks that
`/api/exercises` has `get`, `/api/routines` has `get` and `post`, and
`/api/routines/{routine_id}` has `get` and `put`, and that no `delete` exists
on the routine paths (the contract has no delete, archive or duplicate). Limit:
the test checks the described paths and methods, not full schema equality with
the Markdown contract.
