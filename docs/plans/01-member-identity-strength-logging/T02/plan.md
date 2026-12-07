# T02 fitos-backend: Identity

## Audit

Base `f425b72` has `app/main.py` (FastAPI, `/api/health`), `tests/test_health.py`, `requirements.txt` (fastapi, uvicorn), `requirements-dev.txt` (pytest, httpx), a multi-stage `Dockerfile` (base, test-deps, test, runtime; CI runs the `test-deps` target) and `dsdd.yaml`. There is no database layer, no settings, no migrations, no mailer and no auth code. `fitos-infra/compose.yaml` already provides `db` (postgres:17, db `fitos`, user `fitos`, password `${FITOS_DB_PASSWORD:-fitos-dev-only}`) and `mailpit` (SMTP 1025 on the Compose network). The `backend` service sets no environment, so defaults in `app/config.py` must match Compose: `FITOS_DATABASE_URL` defaults to `postgresql+psycopg://fitos:fitos-dev-only@db:5432/fitos` (literal; the backend service does not receive `FITOS_DB_PASSWORD`, so if someone sets it for `db` they must also set `FITOS_DATABASE_URL`); `FITOS_SMTP_HOST=mailpit`, `FITOS_SMTP_PORT=1025`; `FITOS_PUBLIC_URL=http://localhost:8080`; `FITOS_ALLOWED_ORIGINS=http://localhost:8080,http://127.0.0.1:8080` (Caddy publishes `127.0.0.1:${FITOS_PORT:-8080}`; a different `FITOS_PORT` or `FITOS_DB_PASSWORD` needs the variables set). No infra change is required for the code to work; a `depends_on: db` for `backend` in fitos-infra would be advisable and is left to an infra follow-up. The suite (`python -m pytest`) runs without Docker, so tests run against SQLite through SQLAlchemy and a local SMTP sink; production uses PostgreSQL.

Contract: `auth-api` (frozen). Cases: AUT-001..AUT-015, all Backend/Automated. Case statements are in `delta_AUT.md`.

## Decisions

Technical decisions fixed here (D21 assigns CSRF and token lifetimes to this plan). Items marked **confirm** go to the product owner at review.

1. Stack: SQLAlchemy 2 (sync), `psycopg[binary]` 3, Alembic, `argon2-cffi`. Dev only: `aiosmtpd` for the SMTP sink. Portable column types (`Uuid`, `DateTime(timezone=True)`) so SQLite tests and PostgreSQL share one schema.
2. Passwords: Argon2id with library defaults, hash per user salt. A dummy hash is verified for unknown emails and register always hashes, to equalize timing.
3. Tokens (verification, reset): 32 random bytes, urlsafe; only SHA-256 is stored. Single use (`used_at`). TTL: verification 24 h, reset 1 h. A new token for the same member and purpose invalidates earlier ones.
4. Sessions: server-side rows with an opaque token (hash stored), one `HttpOnly; SameSite=Lax` cookie `fitos_session`, `Secure` when `FITOS_COOKIE_SECURE` is true (off by default for the local HTTP stack, on in production). Absolute lifetime 30 days. The 15-minute access / 30-day rotating refresh of `release-readiness.md` 2.1 is realized with one cookie that is rotated on an authenticated request once it is older than 15 minutes; the previous token stays valid 60 s so parallel tabs do not log out. No `/refresh` route is added because the contract is frozen. **confirm**
5. CSRF: applied as a router-level dependency on every `POST` under `/api/auth`. State-changing requests must carry an `Origin` (or `Referer`) in `FITOS_ALLOWED_ORIGINS`, else `403 csrf_failed`. Requests with a session also need the double-submit pair: cookie `fitos_csrf` (readable by JS, set at sign in) equal to header `X-CSRF-Token`. Pre-session routes (register, verify, resend, login, forgot, reset) use the origin check only. `/logout` without a session cookie needs only the origin check and still answers 204; with a session it needs the double-submit pair, so it can answer `403 csrf_failed`, which the contract does not list. Tests send `Origin` by default and read `fitos_csrf` for the header. The header is not in `auth-api`; web T02 must send it. **confirm; contract wording goes to proposal review if accepted**
6. Throttling: in-process sliding window with an injectable clock. Login: 5 attempts per 60 s per (IP, lower-cased email); every attempt counts, the sixth gets `429 rate_limited`. Resend: 60 s cooldown per lower-cased email, tracked for any email so the response does not reveal existence; `retry_after_s` is the remaining seconds. Forgot-password has no cooldown and never answers 429 (contract: no failure); it only creates a token for an existing member. Single-instance only; a shared store is deferred until there is more than one backend instance.
7. Errors: every failure is `{"error": {"code": ...}}`. Request-validation errors that are not the password length answer `422 invalid_request`; this code is not in the contract. Bad password length is `422 password_too_short`.
8. Emails: sent after the response via `BackgroundTasks` through `smtplib` to `FITOS_SMTP_HOST:FITOS_SMTP_PORT` (default `mailpit:1025`); links use `FITOS_PUBLIC_URL` with `/verify-email?token=` and `/reset-password?token=`. These web paths are not in the contract; web T02 must use them. **confirm**
9. Registering an existing email sends nothing and creates nothing; response body and status are the same as for a new email.
10. Runtime: the runtime CMD is `["sh","-c","python -m app.migrate && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]`; `app.migrate` runs alembic `upgrade head`, retrying every 2 s for up to 30 s while the database starts, and exits non-zero if it never succeeds. `/api/health` therefore answers only after migrations finish; the Compose healthcheck allows 12 x 5 s = 60 s, enough for 30 s of retries plus Python start-up; a `start_period` or `depends_on: db` in fitos-infra would add margin and is an advisable infra follow-up. The engine itself connects lazily so importing the app and the tests never need a database. Session rotation is covered by support tests (decision 4).

## Impact

New packages `app/auth`, `app/security`; new modules `config`, `db`, `models`, `errors`, `clock`, `mail`; `alembic/`; `main.py` registers the router and exception handlers; `Dockerfile` copies `alembic.ini` and `alembic/` in the `base` stage (so `test-deps`, which CI runs, and `runtime` both have them) and changes the runtime CMD. OpenAPI (`/api/openapi.json`) gains eight `/api/auth/*` routes; the backend owns that spec. Web T02 consumes the contract plus the points in decisions 5 and 8.

## Regression

Existing `tests/test_health.py` must keep passing; `/api/health` must not need the database. No other spec cases exist in this repo yet.

## Persisted data

Only the new tables of phase `foundation`. There is no earlier state to transform, so the test with existing data (`test_upgrade_keeps_existing_rows`) creates a database that already holds an unrelated table with rows, upgrades to head and checks those rows survive and the three tables exist; `test_upgrade_downgrade_upgrade` checks the migration is reversible. Rollback is `alembic downgrade base`, which drops only the three tables.

## Verification parts

Each case has one automated test in this repo; manual web validation belongs to delivery.

| Case | Test (`tests/…`) | Contribution |
| --- | --- | --- |
| AUT-001 | test_auth_register: `test_aut_001_new_email_gets_check_email_and_one_mail` | 202 `check_email`; one mail with a link reaches the SMTP sink |
| AUT-002 | test_auth_register: `test_aut_002_existing_email_gets_identical_response` | same status and body, no second member, no mail |
| AUT-003 | test_auth_register: `test_aut_003_short_password_is_rejected` | 11 chars gives 422 `password_too_short`, no member |
| AUT-004 | test_auth_verify: `test_aut_004_valid_link_verifies_the_account` | 200 `verified` and `email_verified_at` is set; signing in afterwards is covered by AUT-007 |
| AUT-005 | test_auth_verify: `test_aut_005_expired_or_used_link_is_410` | expired (clock advanced) and reused tokens give 410 `token_expired_or_used` |
| AUT-006 | test_auth_verify: `test_aut_006_resend_is_limited_by_cooldown` | second resend gives 429 `resend_cooldown` with `retry_after_s` |
| AUT-007 | test_auth_session: `test_aut_007_verified_member_signs_in_with_httponly_samesite_lax_cookie` | 200 member, cookie has HttpOnly and SameSite=Lax (the `Secure` flag is off by default and is not part of the case) |
| AUT-008 | test_auth_session: `test_aut_008_wrong_credentials_are_generic` | known and unknown email give identical 401 bodies |
| AUT-009 | test_auth_session: `test_aut_009_unverified_account_gets_403_and_no_session` | 403 `email_unverified`, no session row, no cookie |
| AUT-010 | test_auth_session: `test_aut_010_sixth_attempt_in_a_minute_is_limited` | sixth attempt gives 429; after 60 s on the fake clock attempts are allowed again |
| AUT-011 | test_auth_session: `test_aut_011_sign_out_ends_the_session` | 204, cookie cleared, `/me` gives 401 |
| AUT-012 | test_auth_session: `test_aut_012_authenticated_route_needs_a_session` | `/me` and a throwaway route using the dependency give 401 without a cookie |
| AUT-013 | test_auth_reset: `test_aut_013_forgot_password_answers_the_same` | registered and unknown email give the same 202 body |
| AUT-014 | test_auth_reset: `test_aut_014_reset_sets_password_and_revokes_every_session` | two sessions both 401 after reset, new password works, old fails |
| AUT-015 | test_auth_reset: `test_aut_015_used_reset_link_is_rejected` | second use gives 410 |

## Phase foundation

Add `app/config.py` (env settings with the defaults above), `app/db.py` (engine, `get_db`, lazy connect), `app/models.py` (`Member`: id, email unique lower-case, password_hash, email_verified_at, display_name nullable, created_at; `Session`: id, member_id, token_hash, previous_token_hash, rotated_at, created_at, expires_at, revoked_at; `EmailToken`: id, member_id, purpose verify|reset, token_hash unique, expires_at, used_at, created_at), `app/errors.py` (`ApiError(status, code, **extra)` and handlers for `ApiError`, validation and 404/405 into the envelope), `app/clock.py` (`now()` overridable in tests). Alembic with `0001_identity.py` creating the three tables and indexes; `env.py` reads the URL from settings. Dockerfile: copy `alembic.ini` and `alembic/` in `base`, runtime CMD as in decision 10. `tests/conftest.py` provides only a SQLite engine, a `client` fixture with dependency overrides (default `Origin` header) and a fake clock; the mail outbox and throttle-reset fixtures are added to it in `primitives`, where those modules exist. `onboarded` in `/me` is `display_name is not null`.

`app/migrate.py` wraps alembic with the retry loop. Tests: the two migration tests described in Persisted data, plus `test_migrate_retries_until_database_is_ready` (a fake failing then succeeding upgrade). Limit: migrations and models are tested on SQLite only; the PostgreSQL `Uuid` type and the unique index on lower-cased email are not exercised against PostgreSQL in this task (emails are lower-cased in code before insert, and the index is on the stored lower-cased column).

## Phase primitives

Also the auth package skeleton: `app/auth/router.py` (`APIRouter(prefix="/api/auth")` with the origin dependency on every POST), `schemas.py` (all request and response models), `__init__.py` (exposes `router`; each later phase adds one import line for its module) and the `include_router` call in `main.py`; later phases do not edit `main.py`. Also adds the mail outbox and throttle-reset fixtures to `tests/conftest.py`. `passwords.py` (hash, verify, dummy verify), `tokens.py` (create, hash, lookup helpers), `throttle.py` (sliding window and cooldown with the clock), `csrf.py` (origin check as a dependency plus double-submit check), `mail.py` (`Mailer` protocol, `SmtpMailer`, outbox recorder for tests; message templates in Spanish with the link). Tests: Argon2id prefix and verify, token hash at rest, CSRF rejects a foreign origin and a missing or wrong header, `SmtpMailer` delivers to an `aiosmtpd` sink on a local port.

## Phase register-verify

`POST /api/auth/register`, `/verify`, `/verify/resend` in `registration.py`. Register: validate length first, hash the password, create the member and the verification token only if the email is new, queue the mail, answer `202 {status: check_email}` either way. Verify: look up by hash, reject expired, used or unknown with 410, set `email_verified_at`, mark used. Resend: cooldown check for any email, issue a new token only for an existing unverified member, answer 202. Every route has the origin dependency. Support tests: `test_register_requires_an_allowed_origin` (403 `csrf_failed`, no member), `test_resend_for_unknown_email_answers_202`. Covers AUT-001..AUT-006.

## Phase session

`POST /api/auth/login`, `/logout`, `GET /api/auth/me` and `deps.current_member`. Login order: throttle, member lookup with dummy verify, wrong password 401, unverified 403, then create the session and set both cookies. Logout always answers 204 and clears the cookies, revoking the session if one exists. `current_member` reads the cookie, rejects revoked or expired rows with 401 and rotates the token when older than 15 minutes. Support tests: `test_logout_with_session_requires_the_csrf_header` (403 without header, 204 with it), `test_session_rotates_after_15_minutes_and_keeps_previous_token_for_60s` (new cookie after 15 min on the fake clock, old token valid 60 s then 401), `test_session_expires_after_30_days`. Adds its module import to `app/auth/__init__.py`. Covers AUT-007..AUT-012.

## Phase reset

`POST /api/auth/password/forgot` (same 202 for any email, token only for an existing member, no cooldown, never 429) and `/password/reset` (length check 422, token check 410, set a new hash, mark the token used, revoke all member sessions). Support tests: `test_forgot_password_never_answers_429`, `test_reset_with_short_password_is_422_and_keeps_the_token`. Tests also include `test_auth_openapi.py`, which asserts the eight routes exist in `/api/openapi.json`. Covers AUT-013..AUT-015.
