# T03 fitos-backend: Profile, onboarding and security settings

## Audit

Base `6d5243c` (the `develop` integration of T02) already carries the identity
work: `app/auth` (`register`, `verify`, `verify/resend`, `login`, `logout`, `me`,
`password/forgot`, `password/reset`), `app/security` (Argon2id, hashed tokens,
throttling and the origin/double-submit CSRF check), the `members`, `sessions`
and `email_tokens` tables from `0001_identity`, and an Alembic runner in the
runtime command. `tests/conftest.py` provides a SQLite engine, a `client` with a
default `Origin` header and a fake clock, an outbox for mail and throttle reset.

There is no profile or preference storage yet. `Member` only has
`display_name`, so `onboarded` is already derived as `display_name is not null`,
but there is no timezone, unit or theme. `Session` has no device. `deps` exposes
only `current_member`; there is no way to identify the current session row.
`csrf` enforces the double-submit pair only for `POST /api/auth/logout`.
`/api/me` does not exist.

Contract `profile-api` (frozen, revision `b8d757e`) defines six authenticated
routes under `/api/me`: `GET|PUT /profile`, `PUT /preferences`, `POST /password`,
`GET /sessions` and `DELETE /sessions/{id}`. It fixes `422` for a blank name or
unknown zone, `403 wrong_current_password`, `204` with the current session kept,
and the session list shape `{id, device, created_at, current}`. Weight stays in
kg in every other contract; `units` is presentation only.

Task cases are ACC-001, ACC-002, ACC-004, ACC-005, ACC-006, ACC-009, ACC-010,
ACC-011 and ACC-012, all Backend/Automated. Web T03 owns the screens, the
browser-zone fallback of ACC-003, the lb display of ACC-007, the manual
timezone warning (ACC-008) and the manual privacy entries (ACC-013).

The proposal was re-frozen at `eaa9178` by the review that clarified
`auth-api` (revision `2342f8e`) and added T09/fitos-backend to re-accredit T02
against it. T03/fitos-backend is derived-affected through T02, so this plan is
built on that reviewed proposal revision and on the post-review integration
base `6d5243c`, with the T02 commit integrated. The clarified `auth-api` keeps
the `X-CSRF-Token` requirement on logout only, and this plan does not change
`/api/auth`: T09 remains the task that re-accredits identity. No infrastructure
change is needed: Compose already provides PostgreSQL and Mailpit, and the
runtime migrates before serving.

## Decisions

Technical decisions fixed by this plan. Items marked **confirm** go to the
product owner at review because they interpret the frozen contract.

1. **Schema.** Add `members.timezone` (`String(64)`, not null, default
   `Europe/Madrid`), `members.units` (`String(2)`, not null, default `kg`),
   `members.theme` (`String(8)`, not null, default `light`) and a nullable
   `sessions.device` (`String(255)`). `locale` is not stored: every response
   reports the constant `es-ES`. `onboarded` stays derived from `display_name`,
   so no flag column is added. The same defaults exist as Python-side and
   server-side defaults, because tests create the schema with
   `Base.metadata.create_all` while the runtime and the migration test use
   Alembic.
2. **Validation.** `PUT /profile` trims `display_name`; an empty or whitespace
   name is `422 blank_display_name`; a name longer than 255 characters is `422
   invalid_request`. `timezone` must be resolvable by `zoneinfo.ZoneInfo`; an
   unknown zone is `422 invalid_timezone` and leaves the stored profile
   untouched. `units` is `kg|lb` and `theme` is `light|dark`; any other value is
   the existing `422 invalid_request` envelope. The contract fixes only the
   `422` status, so these codes are internal and the web shows a field or
   generic message. `PUT /preferences` accepts only `theme`.
3. **Onboarding.** Onboarding is one `PUT /profile` carrying the display name,
   the browser timezone and `kg`; the web falls back to `Europe/Madrid` before
   calling (ACC-003). The member is onboarded as soon as a non-blank
   `display_name` is stored, and `GET /api/auth/me` keeps reporting it without a
   change to `member_data`. A profile edit after onboarding uses the same route.
   `PUT /preferences` cannot complete onboarding.
4. **CSRF.** `/api/auth` keeps exactly the protection the clarified `auth-api`
   (revision `2342f8e`) records: an allowed `Origin`, or an allowed `Referer`
   origin, on every POST, and the `X-CSRF-Token` double-submit pair only on
   logout with a valid session. This plan does not change it; T09 re-accredits
   identity. The new `/api/me` mutations use a separate `csrf_dependency` that
   is a no-op for `GET`, `HEAD` and `OPTIONS` and, for `POST`, `PUT`, `PATCH`
   and `DELETE`, enforces the allowed origin and, when a valid session cookie is
   present, the double-submit pair; a missing or mismatched `X-CSRF-Token`, or
   a foreign origin, is `403 csrf_failed`. Safe methods are skipped, so the
   router-level dependency on `/api/me` never turns an unauthenticated read into
   `403`: `GET /profile` and `GET /sessions` answer `401`, as `profile-api`
   declares. `release-readiness.md` 2.1 asks for origin checks plus a
   double-submit token on state-changing requests, which is exactly this split.
   The `profile-api` contract does not mention the header; web T03 must send it
   for the profile, preference, password and session writes. **confirm**
   (profile-api wording goes to proposal review if accepted; the auth-api
   behavior is unchanged).
5. **Sessions.** `GET /sessions` lists the member's active rows (not revoked,
   not expired), newest first, with `current` true only for the row bound to the
   request cookie. `DELETE /sessions/{session_id}` revokes only the member's own
   row and answers `204`; an unknown id or another member's row is `404`.
   Ending the current session is allowed, answers `204` and clears both
   cookies. `POST /password` checks the new password length first (the same
   12-character rule and `422 password_too_short` as register and reset), then
   the current password (`403 wrong_current_password`), then stores the new
   hash and revokes every other active session while keeping the current one.
   The response is `204`.
6. **Device.** Login stores the request `User-Agent` truncated to 255 characters
   in `sessions.device`; the list returns it as-is or `null` for rows that
   predate the migration or sent no header. Parsing the header into a friendly
   label ("Chrome en macOS") is the web's presentation choice. **confirm** (the
   frozen contract names the field but not its content).
7. **Routes and OpenAPI.** The new router uses prefix `/api/me` and paths
   `/profile`, `/preferences`, `/password`, `/sessions` and
   `/sessions/{session_id}`. The OpenAPI document must list all five paths; the
   backend owns that document.
8. **Portability.** The migration uses plain `add_column`/`drop_column` with
   server defaults and no database check constraints, so the same revision runs
   on PostgreSQL (runtime) and SQLite (tests). Enum-like units and theme are
   validated at the API boundary only; a check constraint would need a table
   rebuild on SQLite, which is out of scope. `tzdata` is added to
   `requirements.txt` so `zoneinfo` resolves IANA zones in the slim runtime
   image as well as on the test machine.
9. **Password rules.** The current password is verified with the existing
   Argon2id helper. The new password may equal the old one; the contract does
   not forbid it. A wrong current password changes nothing, including no
   revocation.

## Impact

New package `app/me` (`router`, `schemas`, `profile`, `security`), a new
`0002_profile` revision and four model columns, one extra `tzdata` dependency,
and changes to `app/main.py`, `app/auth/deps.py`, `app/auth/sessions.py` and
`app/security/csrf.py`. `member_data`, the auth responses and the `/api/auth`
CSRF behavior stay as they are. OpenAPI gains five `/api/me/*` operations. Web T03 consumes the contract plus
decisions 2, 4, 5 and 6. `fitos-infra`, the Dockerfile and the Compose stack are
untouched; the container keeps running the migration before uvicorn.

## Regression

The whole existing suite must keep passing: `tests/test_health.py`,
`test_migrations.py`, `test_security.py`, `test_mailer.py`, all
`test_auth_*.py`, and the T02 contract points AUT-001..AUT-015. In particular,
`/api/auth` keeps its current CSRF behavior byte for byte: origin on every POST
and the double-submit header only on logout with a session, so the logout,
register, verify, reset and `test_csrf_*` tests are unchanged. The new
`/api/me` dependency must leave reads untouched, and `current_member` must keep
returning the same `Member` for `/api/auth/me` and the dependency test.
The migration must remain reversible from `head` to `base`, and `/api/health`
must still work without a database.

## Persisted data

Phase `schema` changes stored data. Before it, `members` rows have no timezone,
units or theme and `sessions` rows have no device. The migration adds the
columns with server defaults `Europe/Madrid`, `kg` and `light`, which backfills
existing members in place, and a nullable device; no timestamp or token is
rewritten. Rollback drops the four columns and leaves the 0001 tables intact.
`test_profile_migration_defaults_existing_rows` upgrades to `0001_identity`,
inserts a member and a session, upgrades to `head` and checks that the existing
email survives, the defaults are filled and the device is null;
`test_profile_migration_downgrade_and_upgrade` checks the downgrade removes the
columns and that a second upgrade works. As in T02, the migration is exercised
on SQLite only; PostgreSQL `Uuid` and server-default behaviour are not executed
here, though both defaults are plain SQL literals that PostgreSQL accepts.

## Verification parts

Each case has one automated test in this repo; the web part and manual
validation belong to delivery.

| Case | Test | Contribution |
| --- | --- | --- |
| ACC-001 | test_acc_profile: `test_acc_001_saving_the_display_name_completes_onboarding` | `PUT /profile` stores the name and `GET /api/auth/me` reports `onboarded` true |
| ACC-002 | test_acc_profile: `test_acc_002_blank_display_name_is_rejected` | a whitespace name gives 422 and the member stays not onboarded |
| ACC-004 | test_acc_profile: `test_acc_004_new_profiles_get_defaults` | after onboarding the profile reports kg, es-ES and light |
| ACC-005 | test_acc_profile: `test_acc_005_member_updates_profile` | 200 and the new name, timezone and unit are returned by the next read |
| ACC-006 | test_acc_profile: `test_acc_006_unknown_timezone_is_rejected` | `Mars/Olympus` gives 422 and the profile is unchanged |
| ACC-009 | test_acc_profile: `test_acc_009_theme_choice_is_kept` | `PUT /preferences` dark gives 200 and a later session still reads dark |
| ACC-010 | test_acc_security: `test_acc_010_password_change_keeps_current_session_and_revokes_others` | 204; the first client stays signed in, the second gets 401, old password fails, new works |
| ACC-011 | test_acc_security: `test_acc_011_wrong_current_password_is_refused` | 403 `wrong_current_password`; the current session and the password are unchanged |
| ACC-012 | test_acc_security: `test_acc_012_member_ends_another_session` | 204; the list marks the current row, the ended session gets 401 and disappears from the list |

## Phase schema

Add the four columns to `app/models.py` and `alembic/versions/0002_profile.py`
as described in Decisions 1 and 8. The migration is the only persisted-data
transition; `tests/test_migrations.py` gains the two tests above, using the
existing `tmp_path` plus `settings.database_url` pattern so Alembic runs against
a throwaway SQLite file. Limit: PostgreSQL is not executed in the suite; the
server defaults and the nullable device are the only new SQL surface and are
plain `ALTER TABLE` operations. After this phase the ORM and the migrated
schema agree, so `Base.metadata.create_all` in the test fixtures also creates the
new columns.

## Phase profile

Create the `app/me` package with `router.py` (`APIRouter(prefix='/api/me',
dependencies=[Depends(csrf_dependency)])`), `schemas.py`
(`ProfileUpdate`, `ProfileResponse`, `PreferencesUpdate`) and `profile.py`
(`GET /profile`, `PUT /profile`, `PUT /preferences`). `app/me/__init__.py`
exposes the router, and `app/main.py` includes it. `GET /profile` returns the
member's values with `locale='es-ES'`; `PUT /profile` trims and validates the
name, validates the zone with `zoneinfo.ZoneInfo` and then stores name, timezone
and units; `PUT /preferences` stores the theme. Both writes require
`current_member` and answer with the profile. `app/security/csrf.py` gains a
separate `csrf_dependency` for `/api/me` (Decision 4): it returns immediately
for `GET`/`HEAD`/`OPTIONS`, and for mutating methods it reuses the origin and
double-submit checks. The existing `csrf`/`post_csrf` path used by `/api/auth`
keeps its current behavior and signature, so logout remains the only auth route
with the header requirement, as the clarified `auth-api` records. Because safe
methods are skipped, the router-level dependency never turns an unauthenticated
read into `403`. Add `tzdata` to `requirements.txt`.

`tests/test_acc_profile.py` has a small `signed_in` helper (register, verify
from the outbox, login) and a `profile` helper that adds the `X-CSRF-Token`
header from `fitos_csrf`. Tests cover ACC-001, ACC-002, ACC-004, ACC-005,
ACC-006 and ACC-009, plus `test_profile_write_needs_the_csrf_header` (403
without the header, 200 with it), an unauthenticated read (401) and
`test_profile_read_is_not_blocked_by_csrf` (GET with a foreign `Origin` and no
session answers 401, proving safe methods skip the origin check). Limits: the
browser-zone fallback and the warning before a timezone change are web-side.

## Phase security

Refactor `app/auth/deps.py` so `current_session` returns the authenticated
`Session` row (with the existing 15-minute rotation and 60-second overlap) and
`current_member` keeps returning the member. `app/auth/sessions.py` stores the
truncated `User-Agent` on login. Add `app/me/security.py`
(`POST /password`, `GET /sessions`, `DELETE /sessions/{session_id}`) and extend
`app/me/schemas.py`, `app/me/router.py` and `app/me/__init__.py`. Revocation
marks `revoked_at`; the list filters revoked and expired rows and marks the row
whose id matches the request session; deleting the current row clears
`fitos_session` and `fitos_csrf`. The password route reuses
`passwords.hash_password` and `passwords.verify_password`, keeps the current
row and revokes the rest in one commit.

`tests/conftest.py` gains a `client_factory` fixture (an `ExitStack` owning
several `TestClient` instances over the same engine, fake clock and dependency
override) and `client` becomes its single-client use, so existing tests do not
change. `tests/test_acc_security.py` covers ACC-010, ACC-011 and ACC-012, plus
`test_sessions_list_marks_the_current_session`,
`test_ending_another_members_session_is_not_found` (404), a short new password
(422 `password_too_short`), an unauthenticated session list (401) and
`test_sessions_read_is_not_blocked_by_csrf` (GET with a foreign `Origin` and no
session answers 401).
`tests/test_profile_openapi.py` asserts that `/api/openapi.json` contains
`/api/me/profile`, `/api/me/preferences`, `/api/me/password`, `/api/me/sessions`
and `/api/me/sessions/{session_id}`. Limits: the friendly device label and the
"sign out others" interaction are web-side; revocation is checked through the
API, not the database.
