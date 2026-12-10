# Plan 05-routine-lifecycle T02 (fitos-backend)

# Shared context

T02 addresses T01 (finding `fitos-backend-T01-F2ff3e2409e2242b7adf84f56fd717d20`, decision `adapt`). T01 implemented the 409 `routine_archived` of `POST /sessions/draft` but session-api was not one of its contracts, so the harness never synchronized `contracts/session-api.md` or its `contracts.lock` entry. T02 only pins that contract and covers RTN-013 point `session` (contract `session-api`). After proposal review it also lists every T01 case (RTN-008, 011-016) so that T01 remains an applicable dependency; those parts only link T01's existing tests.

**Audit of the code at base `b5dc7e2`**
- `app/workouts/service.py:45` `start` already raises `ApiError(409, 'routine_archived')` before the draft is created or `draft_exists` is evaluated; `owned` yields 404 for deleted or foreign routines.
- `app/workouts/router.py:22-23` already documents 404 and 409 (draft exists or routine archived) for `POST /sessions/draft`; `tests/test_ses_openapi.py` covers the route.
- `tests/test_rtn_lifecycle.py::test_an_archived_routine_is_read_only` already starts a draft from an archived routine, asserts 409 `{'error': {'code': 'routine_archived'}}` and that no `WorkoutSession` or draft exists. It is the test frozen by the proposal point `session`.
- `contracts.lock` pins `session-api.md` at `b8d757e` / `bea6e634…`; the frozen contract is `9835081` / `2d395362478965ca…93cbde`. The only diff between both revisions is the `POST /sessions/draft` row: `409 routine_archived` and `404` also for a deleted routine, which matches the code.

**Decisions (Igor, via grill)**
- Review: T02 cases widened to all seven T01 cases (agreement_usable needs addressing tasks to cover them all).
- Scope: contract only. No code, no new tests; the point reuses the existing T01 test and the lock check covers the sync.
- Structure: a single phase, independent of any other phase.

**Impact**: no runtime or persisted-data change. Only the contract copy and lock entry move; `routines-api.md` and the other entries stay untouched.

**Regression**: RTN-008, RTN-011-RTN-016 (suite `default`, whole backend suite incl. `test_contract_copies_match_the_lock`).

## Phase session_contract

Goal: bring `contracts/session-api.md` to fitos-docs `9835081` (sha256 `2d395362478965ca…93cbde` as pinned in the proposal) and update the `session-api.md` entry of `contracts.lock` to revision `9835081ab548561fa87078dcec6f3a7a4dd115ea` and that sha256. The harness synchronizes both from the proposal's `session-api` contract (the lock is never edited by hand); no other file changes.

Verification: `tests.test_auth_contract::test_contract_copies_match_the_lock` proves the copy matches the lock; the existing `tests.test_rtn_lifecycle::test_an_archived_routine_is_read_only` and `tests/test_ses_openapi.py` keep passing against the pinned contract. No persisted data is written (`changes_data: false`).

Task parts: RTN-008, RTN-011, RTN-012, RTN-014, RTN-015 and RTN-016 each link the T01 test already present and passing at base `b5dc7e2` (no new code); they confirm those behaviours still hold with session-api pinned.

Task part for RTN-013 (point `session`): link `test_an_archived_routine_is_read_only`, which asserts that starting a draft from an archived routine answers 409 `routine_archived` and creates no draft. T02 contributes that this behaviour is now pinned to session-api `9835081`.
