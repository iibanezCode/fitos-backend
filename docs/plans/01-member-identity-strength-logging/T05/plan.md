# T05 fitos-backend: Session draft, resume and version conflict

## Audit

The base is the `develop` integration of T04 (`1d5cf2c` plus the implemented T04
work). It has `app/auth`, `app/security`, `app/me`, `app/catalog` and
`app/routines`, the models `Member`, `Session` (authentication), `Exercise`,
`Routine`, `RoutineExercise`, `WorkoutSession`, `WorkoutSessionExercise` and
`WorkoutSessionSet`, and Alembic revisions `0001_identity`, `0002_profile` and
`0003_catalog_routines`. `app/routines/snapshot.py::start_from_routine(db, member,
routine, now)` already copies a routine into a `workout_sessions` row (with
`finished_at` and `deleted_at` null) with its exercises and one pending set per
target set (target reps, `weight_kg` and `reps` null, `completed` false), as D23
asks; nothing outside tests calls it yet. `app/errors.py` turns
`ApiError(status, code, **extra)` into `{error: {code, **extra}}` and every
validation failure into `422 invalid_request`. Routers use prefix `/api`, depend
on `current_member` and carry `csrf_dependency`, so a mutating request needs the
allowed origin and the double-submit header and an anonymous call is
`401 unauthenticated`. `tests/conftest.py` builds a SQLite engine with
`Base.metadata.create_all`, an empty catalog (opt-in `seeded` fixture), a `client`
with an allowed origin and a fake clock; `tests/test_rtn.py` shows the
`member_client`, `headers`, `body` and `create` helpers. There is no `/api/sessions`
route, no version column and no draft concept, and `contracts/` vendors
`auth-api`, `profile-api` and `routines-api` only.

Contract `session-api` (frozen at `b8d757e`, sha256 `bea6e634...562c7d`) fixes the
draft routes this task owns: `GET /sessions/draft` (`200 {draft}` or `204`),
`POST /sessions/draft` with `{routine_id}` (`201`, `409 draft_exists {draft}`,
`404`), `PUT /sessions/draft` with `{base_version, exercises: [{exercise_id,
notes?, sets: [{weight_kg, reps, completed}]}]}` (`200` with
`version = base_version + 1`, `409 version_conflict {draft}` keeping the saved
draft) and `DELETE /sessions/draft` (`204`). `POST /sessions/draft/finish` and
`GET /exercises/{id}/last-time` belong to T06 in this repo and are not built
here.

The task covers SES-001, SES-002, SES-004, SES-005, SES-006 and SES-007, all
Backend/Automated. SES-004 also has a manual Web point that belongs to delivery.
The rules come from SES-R01 (at most one draft with an integer version, one
pending set per target set, resumable on another device) and SES-R02 (a stale
save keeps the saved draft and answers `409 version_conflict` with it). Decision
D23 sets the pending-set shape, D17 puts a session on the day of its
`started_at` (not used here) and D03 is web-side. The proposal review snapshot
shows T05/fitos-backend as derived-affected through T04 only.

## Decisions

1. **Layout.** New package `app/workouts` (`schemas.py`, `service.py`,
   `router.py`), not `app/sessions`, because `app/auth/sessions.py` already means
   authentication sessions. The router uses prefix `/api`, every route depends on
   `current_member` and the router carries `csrf_dependency`, exactly like
   `app/routines`. It is included in `app/main.py` after the routines router.
   `app/routines/snapshot.py` and `app/models.py` constructors are reused and
   `snapshot.py` is not edited.
2. **A draft is a workout session with a draft owner (scope call).** T04
   already stores in-progress sessions as `workout_sessions` rows with
   `finished_at` null and said T05 would add its own columns by a new revision.
   This task adds `workout_sessions.draft_of` (nullable `Uuid`, a unique index)
   and the draft of a member is the row with `draft_of = member.id`. Starting a
   draft calls `start_from_routine` and then sets `draft_of`, so the unique index
   enforces "at most one draft" in the database for both PostgreSQL and SQLite.
   A partial unique index on `member_id where finished_at is null` was
   rejected: T04's `test_a_deleted_session_does_not_count_as_performed` creates
   two unfinished sessions for one member through `start_from_routine` and would
   fail, and changing implemented T04 evidence is out of scope. Rows made by
   `start_from_routine` alone leave `draft_of` null and are not drafts.
   Handover to T06: finishing must set `finished_at` and clear `draft_of` in the
   same transaction. **confirm**.
3. **Version and atomic save.** `workout_sessions.version` is a not-null integer
   with server default 1, so a new draft is `version 1` and existing rows are
   backfilled. `PUT` runs `UPDATE workout_sessions SET version = version + 1
   WHERE id = ? AND draft_of = ? AND version = :base_version` and checks the
   row count; only when it is 1 does it replace the children and commit, in one
   transaction. When it is 0 the transaction is rolled back and the member's
   draft is read again: if none exists (for example a discard committed in
   between) the answer is `404 not_found`, otherwise `409 version_conflict` with
   that draft, whether `base_version` is below or above the stored version. Two saves with the same `base_version` therefore cannot
   both win. `started_at`, `routine_id` and `routine_name` never change; fields
   the contract does not list are ignored.
4. **Targets survive a save.** The contract's set body has no `target_reps`, but
   the pending sets carry one. `workout_session_sets.target_reps` becomes
   nullable. On save, the server matches each incoming exercise to the stored
   exercise with the same `exercise_id` (taking the stored ones in order), and each
   incoming set to the stored set at the same position, and keeps that
   `target_reps`; a new exercise, a new set or a set past the stored ones gets
   `target_reps` null. The draft response returns `target_reps` as an additive
   field so the web can show the target. **confirm** the additive field.
5. **Draft shape.** `{id, routine_id, routine_name, started_at, version,
   exercises: [{exercise_id, slug, name, notes, sets: [{weight_kg, reps,
   target_reps, completed}]}]}` in stored order. A pending set is `weight_kg null,
   reps null, completed false` with its `target_reps` (D23). Loads are JSON
   numbers (`float` in the response model), never strings, and are stored as
   `Numeric(7, 2)` in kg; units are presentation only. `started_at` is ISO 8601
   with offset: SQLite returns naive datetimes, so the service passes the stored
   value through `clock.aware` before building the response.
6. **Start.** `POST` loads the routine with `service.owned`, so a missing or
   another member's routine is `404 not_found`. If the member already has a draft
   it answers `409 draft_exists` with that draft and creates nothing. Two starts
   racing past the check hit the unique index; the `IntegrityError` is caught, the
   transaction rolled back and the winner's draft returned in the same
   `409 draft_exists`. The error body is `{error: {code: "draft_exists", draft:
   {...}}}` (the draft encoded with `jsonable_encoder`), the same way `ApiError`
   already carries extras; `version_conflict` uses the same shape. **confirm**
   that the web reads `error.draft`.
7. **Save validation.** The body is `{base_version, exercises}`: `base_version` an
   integer at least 1; `exercises` 0 to 40 items (an empty list is allowed, so a
   member can remove everything while logging); each exercise has an
   `exercise_id` that must exist in the catalog (`422 unknown_exercise`), optional
   `notes` up to 500 and 0 to 40 sets; a set has `weight_kg`
   (`null` or 0 to 99999.99, rounded half up to two decimals), `reps` (`null` or an
   integer 0 to 1000) and `completed` (strict boolean). A schema violation is the
   existing `422 invalid_request`. A completed set with zero reps or no load is
   accepted while logging; rejecting it is the job of finish (T06, SES-012). A
   `PUT` with no draft answers `404 not_found` (for example after a discard on
   another device); the contract lists only the version conflict, so this is a
   plan-level choice. The limits are plan-level too. **confirm**.
8. **Read and discard.** `GET` answers `200` with the draft or an empty `204`.
   `DELETE` removes the draft row with its exercises and sets (a hard delete,
   because `deleted_at` belongs to finished sessions and T07) and answers `204`
   whether or not a draft existed. Neither touches another member's rows.
9. **Portability.** One revision `0004_session_drafts` using `batch_alter_table`
   for the nullable change, a plain `add_column`, and a plain unique index, no
   partial index and no database enum, so it runs on PostgreSQL and on SQLite.
   The suite builds tables with `create_all` from the models; the models declare
   the same columns and index.

## Impact

New package `app/workouts`, three schema changes in `app/models.py` and
`alembic/versions/0004_session_drafts.py`, two lines in `app/main.py`, a vendored
`contracts/session-api.md` with its `contracts.lock` entry, and new tests
`tests/test_ses.py`, `tests/test_ses_openapi.py` and three more in
`tests/test_migrations.py`. OpenAPI gains `/api/sessions/draft` with `get`,
`post`, `put` and `delete`. T06 adds finish and last-time in the same package and
reuses `draft_of`, `version` and the nullable target (Decisions 2 to 4). Web T05
consumes the contract and Decisions 4 to 7. `app/routines`, `app/catalog`,
`app/auth` and `app/me` behavior is unchanged, and `fitos-infra` is untouched
because the runtime image already migrates before serving.

## Regression

The whole existing suite must keep passing: `test_health`, `test_migrations`
(`0001` to `0003` cases), `test_security`, `test_mailer`, all `test_auth_*`,
`test_acc_*` and `tests/test_rtn.py` and `tests/test_rtn_openapi.py`, which this
task does not edit. `start_from_routine` still leaves `draft_of` null and
`version` 1, so T04's tests that create several sessions for one member keep
passing. The empty-catalog default of the fixtures stays, and the migration stays
reversible from `head` to `base`.

## Persisted data

Phase `schema` changes stored data. Before it the database is at
`0003_catalog_routines`: `workout_sessions` rows hold no version or draft owner,
and every `workout_session_sets` row has a not-null `target_reps`. The revision
adds `version` with server default 1, so existing rows get `1`, adds `draft_of`
as null (so no existing row becomes a draft), and relaxes `target_reps` to
nullable without changing any value. Rollback backfills a null `target_reps`
with the set's `reps` or 1, drops the index and both columns and restores
not-null; it keeps every session and set row, but drafts created since lose
their version and owner and become unfinished sessions.

`test_draft_migration_keeps_existing_sessions` upgrades to `0003`, inserts a
member, a routine, an exercise and a finished session with a set, upgrades to
`head`, and checks that every old value survives, `version` is 1, `draft_of` is
null and `target_reps` is unchanged. `test_draft_migration_allows_one_draft_per_member`
checks that two sessions with a null `draft_of` for one member are fine and a
second row with the same `draft_of` fails. `test_draft_migration_downgrade_and_upgrade`
inserts a set with a null `target_reps`, downgrades to `0003`, checks the
backfill and the kept rows, and upgrades again. As before, the migration runs on
SQLite only in the suite; PostgreSQL is not executed here.

## Verification parts

Each case has one automated test in this repo, using the names and classname
the frozen proposal already records (`tests.test_ses`). Web parts and the manual
SES-004 point belong to delivery.

| Case | Test | Contribution |
| --- | --- | --- |
| SES-001 | `test_starting_a_routine_creates_the_draft`: `POST /sessions/draft` for a three-exercise routine | 201, version 1, `started_at` parsed with an offset, one pending set per target set with target reps and no load, and `GET` returns the same draft |
| SES-002 | `test_starting_with_an_existing_draft_conflicts`: a second `POST` | 409 `draft_exists` with the existing draft, and still one draft in the database |
| SES-004 | `test_a_draft_saved_on_one_device_resumes_on_another`: save from one client, `GET` from a second client of the same member | the second client receives the same draft and version |
| SES-005 | `test_each_accepted_save_raises_the_version`: two saves with the current `base_version` | 200 with version 2, then 3 |
| SES-006 | `test_the_member_discards_the_draft`: `DELETE` | 204, `GET` is 204 and no draft, exercise or set rows remain |
| SES-007 | `test_a_stale_save_keeps_the_saved_version`: client B saves version 2, client A saves with `base_version` 1 | 409 `version_conflict` with version 2 and the draft is byte-for-byte unchanged |

## Phase schema

Add `version` and `draft_of` (with `Index('uq_workout_sessions_draft_of',
unique=True)`) to `WorkoutSession` and make `WorkoutSessionSet.target_reps`
nullable in `app/models.py`, and write `alembic/versions/0004_session_drafts.py`
(down revision `0003_catalog_routines`) as in Decisions 2, 3, 4 and 9, with a
downgrade that backfills before restoring not-null. `tests/test_migrations.py`
gains the three tests above using the existing `tmp_path` plus
`settings.database_url` pattern, building the `0003` state by upgrading to that
revision. After this phase the ORM and the migrated schema agree. Limit:
PostgreSQL is not executed here.

## Phase drafts

Create `app/workouts/__init__.py`, `schemas.py` (`DraftResponse` and its nested
models, Decision 5, plus the start body), `service.py` (`current_draft`, `start`,
`discard`, member-scoped, with the race handling of Decision 6) and `router.py`
(`GET`, `POST` and `DELETE /api/sessions/draft`; `GET` declares its `204`, `POST`
declares `404` and `409` and `DELETE` its `204` through `responses=` so OpenAPI
describes them), and include the router in
`app/main.py`. `start` calls `snapshot.start_from_routine` and sets `draft_of`.
`tests/test_ses.py` starts here with the shared helpers and the tests for SES-001,
SES-002 and SES-006, plus `test_reading_without_a_draft_answers_204`,
`test_starting_needs_an_owned_routine` (unknown id and another member's routine
are 404 and nothing is stored), `test_a_racing_start_answers_draft_exists` (the
existence check is made to miss once so the unique index decides, and the answer
is still 409 with the winner's draft) and
`test_draft_routes_need_a_session_and_the_csrf_header` (401 anonymous, 403
without the header on `POST` and `DELETE`) and
`test_each_member_has_their_own_draft` (two members each start a draft, so both
exist at once; the second member's `GET` and `DELETE` never see or remove the
first member's draft, and the first member's draft and version are unchanged). `PUT` does not exist in this phase, so the SES-004
test is written in phase `save`, where it can use the real save route.
Limit: the web sheet and device handling are web-side.

## Phase save

Add `SaveDraft` and its nested inputs to `schemas.py` (Decision 7), `save` to
`service.py` with the compare-and-set update, the child replacement, the target
matching of Decision 4 and the conflict response, and `PUT /api/sessions/draft` to
`router.py`, declaring `404` and `409` through `responses=` so OpenAPI
describes them. Tests: SES-004 (`test_a_draft_saved_on_one_device_resumes_on_another`: client A
starts a draft and saves it with `PUT`, then client B, a second `client_factory`
client signed in as the same member, reads `GET /sessions/draft` and gets the
same draft and version), SES-005 and SES-007 (clients B and A signed in as the
same member), plus `test_the_save_route_needs_a_session_and_the_csrf_header`
(`PUT /api/sessions/draft` is 401 anonymous and 403 without the double-submit
header, and the stored draft is unchanged),
`test_a_save_keeps_target_reps_and_started_at` (a save without `target_reps`
leaves the targets and `started_at` as they were, and a new set has a null
target), `test_a_save_replaces_exercises_and_sets_in_order` (reorder, remove and
add an exercise and a set; positions are contiguous and the next `GET` matches)
and `test_a_save_rejects_invalid_bodies_and_changes_nothing` (unknown exercise
`422 unknown_exercise`, negative load, missing `base_version` and
`base_version` 0 `422`, a `base_version` above the stored version `409
version_conflict` with the saved draft, a save without a draft `404`, and the
version and rows are unchanged), plus
`test_another_member_cannot_save_onto_my_draft` (a second member without a draft
gets `404` on `PUT`, and with their own draft a `PUT` changes only that draft,
leaving the first member's draft and version as they were). Limits: `PUT`
carries no draft identity (the contract has none), so a stale client holding
version 1 of a discarded draft can save onto a newly started draft that is also
at version 1; closing that needs a contract change such as a draft id, which is
outside this task. Matching `target_reps` by `exercise_id` in order is
approximate when the same exercise appears twice and is reordered. The checks
that a completed set has reps and a load belong to finish in T06; the
two-client tests are sequential, and the atomicity of the update is argued from
the single conditional statement, not from a threaded test.

## Phase contract

Copy `contracts/session-api.md` from `fitos-docs` at `b8d757e` into `contracts/`
byte for byte and add its entry (revision `b8d757e`, sha256
`bea6e634fcb1bf71cc475505b32e6e68a198dde447d93764159ac8c574562c7d`) to
`contracts.lock`, as the other contracts already are. Add
`tests/test_ses_openapi.py` with `test_openapi_describes_every_draft_route`,
which checks that `/api/sessions/draft` has `get`, `post`, `put` and `delete`, that
`POST` and `PUT` document a 409 response, and that no `/sessions/draft/finish`
or last-time route is described yet. Limit: the test checks described paths,
methods and response codes, not full schema equality with the Markdown
contract; the T06 finish and last-time routes are added by that task.
