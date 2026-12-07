# T09 fitos-backend: Accredit identity against the clarified auth contract

## Audit

The integrated producer (T02, `42e6ba8`) already serves every route of
`/api/auth`. The review that re-froze the proposal clarified `auth-api` to
revision `2342f8e` (sha256 `de8abaf5...`) and added this task to re-accredit T02
against it. Comparing the repository copy `contracts/auth-api.md` (revision
`b8d757e`) with the new revision shows three clarifications and no change to any
route or body, and the only changed table row is `logout` (its request cell now names the CSRF header and it gains the `403 csrf_failed` failure); the generic `403 csrf_failed` on every POST and `422 invalid_request` are written in the prose, and T02 already honours them:

1. Every POST needs an allowed `Origin`, or an allowed `Referer` origin when
   `Origin` is absent, otherwise `403 csrf_failed`. Logout with a valid session
   also needs `X-CSRF-Token` equal to the `fitos_csrf` cookie, otherwise
   `403 csrf_failed`.
2. Verification and reset emails link to `/verify-email?token=...` and
   `/reset-password?token=...`.
3. Malformed request bodies return `422 invalid_request`.

The code already behaves that way: `app/security/csrf.py` falls back to the
`Referer` origin and enforces the double-submit pair on logout with a valid
session; `app/mail.py` builds both links from `FITOS_PUBLIC_URL`;
`app/errors.py` maps validation errors to `invalid_request`. What is missing is
the repository's copy of the contract (and its lock entry), which still names
the old revision, and tests for the clarified points. Existing coverage:
AUT-001 asserts the verify link path, `test_logout_with_session_requires_the_csrf_header`
covers a missing header, `test_http_and_validation_errors_use_the_error_envelope`
covers `invalid_request` for `register` only, and only foreign `Origin` is tested.
Not covered: the `Referer` fallback (allowed, foreign, absent), the reset link
path, a logout header that differs from the cookie, and `invalid_request` on the
other POST routes.

Cases AUT-001 to AUT-015 are all Backend/Automated and keep the behaviour T02
tested, so no production code is expected to change. `profile-api` is untouched
(revision `b8d757e` in the proposal and in the lock).

No persisted data is written: no migration, model or schema change.

## Decisions

Fixed with the product owner before this plan.

1. **Scope.** Contract copy, lock and tests only; `app/` is not edited. No phase lists `app/`, and
   by the code none of the ten tests in `tests/test_auth_contract.py` (the lock test and the nine behaviour tests) should need a change there. If one
   fails because of production behaviour, the plan is revised and reviewed again
   before `app/` is touched, and the failure is recorded as a finding, not fixed
   silently.
2. **New tests.** One new file, `tests/test_auth_contract.py`, groups the tests
   for what this contract revision clarified, so they review as one unit.
3. **Case links.** Each AUT case is linked to the existing `test_aut_NNN` test
   from T02. They pass at the tested commit and need no duplicate. The new tests
   are linked as phase `test_links`.
4. **No cleanup.** The duplicated CSRF logic between `csrf()` and
   `csrf_dependency()` stays as it is.
5. **CI image.** The lock test reads files that the `test-deps` stage does not
   copy, so the `Dockerfile` copies them there (chosen over embedding the sha in
   the test or skipping when the files are missing).
6. **PyYAML.** `requirements-dev.txt` gains `pyyaml>=6,<7`, test-only, so the
   lock check parses `contracts.lock` properly and keeps working as later tasks
   add contracts. It is not added to `requirements.txt`: the runtime does not
   read YAML. Decided by the product owner over reading the lock with the
   standard library. Consequence: any environment that runs the `default` suite
   (`python -m pytest`) must have `requirements-dev.txt` installed again after
   this change. The `test-deps` image does so on build. For the environment that
   DSDD uses, `dsdd.yaml` has no install step and nothing in this plan shows that
   it reinstalls, so it is a precondition, not a fact: before declaring the phase
   done the implementer runs `pip install -r requirements-dev.txt` in that
   environment and confirms that `import yaml` works there. Until then only the
   lock test fails, because the import is inside the test function. The
   implementer also verifies on a clean checkout (fresh virtual environment,
   `pip install -r requirements-dev.txt`, then `python -m pytest`).
7. **Binding links.** `propose.yaml` points its backend test links at
   `tests.test_aut.*` names that do not exist; those are provisional (see the
   proposal notes). The `verification_parts` of this plan, which name the real
   T02 tests, are the binding links.

## Impact and regression

Only `contracts/`, `contracts.lock`, `requirements-dev.txt`, the `test-deps`
stage of the `Dockerfile` and one new test file change. The full
`default` suite (pytest) is the regression run; the T02 and T03 tests must still
pass unchanged. The lock check is local to the repository and does not depend
on the docs checkout at test time.

## Phase contract-sync

Goal: make the repository copy match the frozen contract.

- Replace `contracts/auth-api.md` with the file of revision `2342f8e`, byte for
  byte (sha256 `de8abaf5b32e19334a658fd142f4b8cb682edc80565bfa3072e669fe9a69fe63`).
- Set the `auth-api.md` entry of `contracts.lock` to revision
  `2342f8e5936b95457c3761ca0287576aa6324d31` and that sha256. The `profile-api.md`
  entry stays.
- Add `pyyaml>=6,<7` to `requirements-dev.txt`.
- In the `Dockerfile`, add `COPY contracts ./contracts` and
  `COPY contracts.lock .` to the `test-deps` stage. CI builds that target and
  runs pytest inside it (`.github/workflows/ci.yml`), and the stage only copies
  `requirements-dev.txt` and `tests` on top of `base`, so without these lines the
  lock test would fail there while passing in the worktree. `base` and `runtime`
  stay unchanged, so the runtime image does not ship the contracts.
- Create `tests/test_auth_contract.py` with `test_contract_copies_match_the_lock`:
  parse `contracts.lock` with PyYAML and, for every entry under the `entries` key (the file
  also holds `schema: 1`, which is not an entry), hash the matching
  file under `contracts/` and compare it with the entry's sha256, so no copy and
  lock can drift apart. `import yaml` goes inside the test function, not at module
  level: in an environment that has not reinstalled `requirements-dev.txt`, only
  this test then fails, and pytest still collects and runs the other tests (a
  collection error would exit with code 2, outside the suite's accepted `[0, 1]`,
  and hide every AUT link). This test already passes before the change, because
  the current lock matches the old copy; it detects drift between copy and lock,
  not that the copy is revision `2342f8e`. That is established by the byte-for-byte
  copy of this phase and by DSDD's verification of the phase against the frozen
  contract hash. It covers `auth-api.md` and `profile-api.md`.

Independent of other phases (`review_depends_on: []`).

## Phase contract-tests

The registration, verification and login steps the logout and reset tests need
are small helpers defined locally in `tests/test_auth_contract.py`; no other test
module is imported or edited.

Goal: cover the clarified behaviour with automated tests in
`tests/test_auth_contract.py`. The `client` fixture sets a default `Origin`
header and httpx cannot drop it per request, so tests that need no `Origin` call
`client.headers.pop('Origin')` first; the logout test without the cookie deletes
`fitos_csrf` from `client.cookies`.

- `test_every_post_route_requires_an_allowed_origin`: a foreign `Origin` on each
  of the seven POST routes of `/api/auth`, taken from `app.routes` so a new route
  cannot slip by (`register`, `verify`, `verify/resend`,
  `login`, `logout`, `password/forgot`, `password/reset`) answers
  `403 csrf_failed`. Each request sends a valid JSON body (`{}` is enough), so
  the test exercises the origin check and not body parsing.
- The three `Referer` tests below use the `outbox` and `engine` fixtures: without
  `outbox` the default mailer targets `mailpit`, and `engine` is needed to assert
  that no member is created.
- `test_post_without_origin_accepts_an_allowed_referer`: `POST /api/auth/register`
  with no `Origin` and a `Referer` whose origin is read from `settings.allowed_origins` answers `202`.
- `test_post_without_origin_rejects_a_foreign_referer`: same request with a
  foreign `Referer` answers `403 csrf_failed` and creates no member.
- `test_post_without_origin_or_referer_is_csrf_failed`: neither header answers
  `403 csrf_failed`.
- `test_foreign_origin_wins_over_an_allowed_referer`: a foreign `Origin` with an
  allowed `Referer` answers `403 csrf_failed`, since `Referer` is only a fallback.
- `test_logout_with_session_rejects_a_mismatched_csrf_header`: with a valid
  session, a header that differs from the `fitos_csrf` cookie answers
  `403 csrf_failed` and the session still works afterwards.
- `test_logout_with_session_and_without_csrf_cookie_is_csrf_failed`: with a valid
  session and the header but no `fitos_csrf` cookie, logout answers
  `403 csrf_failed`.
- `test_reset_email_links_to_the_reset_password_page`: the `outbox` fixture only
  records `(recipient, purpose, token)`, so this test uses `SmtpMailer` against an
  `aiosmtpd` controller, as AUT-001 does. Registration and verification go through
  the `outbox`; the `SmtpMailer` override is installed only for the
  forgot-password request, so the controller receives exactly one message, whose
  body contains the `public_url` setting followed by `/reset-password?token=`.
- `test_malformed_bodies_are_invalid_request_on_every_post_route`: an empty JSON
  object and a non-JSON body sent to `register`, `verify`, `verify/resend`,
  `login`, `password/forgot` and `password/reset` answer `422 invalid_request`.
  `logout` takes no body and is excluded. This also covers the non-JSON case for
  `register`, which the existing envelope test does not.

Depends on `contract-sync` because the file is created there.

## Verification parts

All fifteen parts reuse the T02 tests, which are the task contribution
accredited against the clarified contract:

- AUT-001 to AUT-003: `tests.test_auth_register`, `test_aut_001`..`test_aut_003`.
- AUT-004 to AUT-006: `tests.test_auth_verify`, `test_aut_004`..`test_aut_006`.
- AUT-007 to AUT-012: `tests.test_auth_session`, `test_aut_007`..`test_aut_012`.
- AUT-013 to AUT-015: `tests.test_auth_reset`, `test_aut_013`..`test_aut_015`.

Web-side manual points of AUT-003 and AUT-005 belong to the web tasks and to
delivery, not to this plan.
