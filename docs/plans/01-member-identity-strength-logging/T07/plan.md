# T07 fitos-backend: History list, detail and delete

## Audit

The base is `develop` after T06 (`e598a4c`). `app/workouts` owns the draft routes, `finish` and `last-time`. A finished session is the former draft row: `workout_sessions` with `finished_at` set, `draft_of` NULL, `deleted_at` NULL, `routine_name` and `started_at` kept, and only completed sets left (T06 Decisions 1 and 5). `deleted_at` already exists since `0003_catalog_routines` and `last_time` already excludes rows where it is set, so a soft delete needs no migration. `workouts/service.py` has `ordered_exercises`, `ordered_sets` and `finished_detail` (session id, routine, timestamps, exercises with sets as numbers); `ApiError(status, code, **extra)` renders `{error: {code, ...}}`, schema violations are `422 invalid_request`, an unknown path parameter type is the same. `csrf_dependency` skips GET and checks origin and the CSRF cookie/header on other methods. SQLite returns naive datetimes, so `clock.aware` is applied to every stored timestamp that is read back. No history route exists yet (T08 adds weekly progress). `contracts/` holds only auth, profile, routines and session, and `contracts.lock` has no `history-api.md` entry, so this task vendors it.

Contract rows owned by this task (`contracts/history-api.md`, revision `b8d757e`, sha256 `a57781c3...0fd0`, declared in the frozen proposal but not yet vendored in this repo): `GET /sessions?cursor=` answering `200 {items: [{id, started_at, routine_name, duration_s, sets, volume_kg}], next_cursor}` newest first; `GET /sessions/{id}` answering `200 {session}` with exercises, completed sets, volume per exercise and notes, or `404` (also deleted or another member's); `DELETE /sessions/{id}` answering `204` or `404`, after which weekly figures and last-time no longer include the session. Timestamps are UTC ISO 8601; grouping is the client's job.

Cases: HIS-001 to HIS-004, all Backend/Automated (HIS-001 is a contract case also tested by T07/fitos-web; HIS-004's web half is manual). Rules: HIS-R01 and D17 (a session belongs to its `started_at`).

One structural hazard: `GET /api/sessions/draft` and `DELETE /api/sessions/draft` already exist, and the new `/api/sessions/{id}` routes share the prefix.

## Decisions

1. **New package `app/history`** (`schemas.py`, `service.py`, `router.py`), included in `app/main.py` after the workouts router. Its router uses prefix `/api`, `current_member` and `csrf_dependency` like the others. `app/workouts`, `app/models.py` and the Alembic versions are not edited; it reuses `ordered_exercises` and `ordered_sets`. Because the workouts router is registered first, `/api/sessions/draft` keeps matching the draft routes; the id parameter is a `UUID`, so any other text on `/sessions/{id}` is `422 invalid_request`. A test pins that `GET` and `DELETE /api/sessions/draft` still answer as before. **confirm** the separate package.
2. **What counts as history.** A row of the member with `finished_at` not null and `deleted_at` null. Drafts (`finished_at` null) never appear, so a draft id answers 404 in detail and delete.
3. **Order and cursor.** Newest first by `started_at` (D17), ties by `id`, both descending. The cursor is opaque (base64url of the last row's `started_at` and `id`) and keyset-based: the cursor keeps the full microsecond ISO timestamp and the comparison runs on the `clock.aware` value of the stored (naive on SQLite) `started_at`; the next page is the rows strictly before that pair. A page holds 20 items (a constant; the contract has no limit parameter). `next_cursor` is null on the last page; fetching one extra row decides it. An undecodable or malformed cursor is `422 invalid_request`. This keeps paging stable when a session is deleted between requests. **confirm** the page size and `started_at` ordering.
4. **List item.** `{id, started_at, routine_name, duration_s, sets, volume_kg}`: `sets` is the count of the stored sets (all completed), `volume_kg` the sum of `weight_kg × reps` in `Decimal` rounded half up to two decimals and returned as a JSON number, `duration_s` is `finished_at - started_at` in whole seconds, floored, never negative, the same arithmetic as T06's summary. Sets and volume come from one grouped query over the page's ids, not one query per row.
5. **Detail shape.** `{session: {id, routine_id, routine_name, started_at, finished_at, duration_s, sets, volume_kg, exercises: [{exercise_id, slug, name, notes, volume_kg, sets: [{weight_kg, reps}]}]}}`: T06's finished session extended with the summary figures and `volume_kg` per exercise, stored order, loads as numbers, timestamps timezone-aware. Notes are the per-exercise notes; a session has no note of its own. **confirm**.
6. **404 for everything unseen.** Another member's session, a deleted one, a draft and a random UUID all answer `404 not_found` with the same body, so nothing reveals existence (HIS-003).
7. **Delete is soft and conditional.** One `UPDATE workout_sessions SET deleted_at = now WHERE id = ? AND member_id = ? AND finished_at IS NOT NULL AND deleted_at IS NULL`, row count checked: 1 gives an empty `204`, 0 gives `404 not_found`, and a second delete is therefore a 404. Rows and children stay in the database, which is what `last_time` already expects. T08 must filter on `deleted_at IS NULL`; its own plan owns that. **confirm** soft delete.
8. **"Needs confirmation" (HIS-004) is a client step.** The contract has no confirmation field, so the API cannot tell a confirmed delete from an unconfirmed one. The backend half of the case is proven as: the session stays in list, detail and last-time until `DELETE` is actually sent, a `DELETE` without the session cookie is 401 and without the allowed origin or CSRF header is 403 and changes nothing, and after a 204 the session is gone from list, detail and last-time. The confirmation dialog belongs to T07/fitos-web (Manual). **confirm** that no server-side confirmation parameter is added.
9. **No schema change and no index.** Listing filters by `member_id` (indexed) and orders in memory-sized pages; an index on `(member_id, started_at)` would need a migration and is not justified at this volume.

## Impact

New `contracts/history-api.md` and its `contracts.lock` entry, new `app/history/*`, one `include_router` line in `app/main.py`, new `tests/test_his.py` and `tests/test_his_openapi.py`. OpenAPI gains `/api/sessions` (`get`) and `/api/sessions/{session_id}` (`get`, `delete`). Draft routes, finish, last-time, auth, catalog and profile are unchanged. Routines code is unchanged, but `app/routines/service.py` `last_performed` already excludes rows with `deleted_at`, so deleting a session changes `last_performed_at` in `GET /api/routines` to the previous finished session (or null); this is intended and the delete test asserts it. T08 reads the same finished rows and must exclude `deleted_at`; T07/fitos-web consumes Decisions 3 to 5 and 8. `fitos-infra` is untouched.

## Regression

The whole suite keeps passing: `test_health`, `test_migrations` (`0001` to `0004`), `test_security`, `test_mailer`, `test_auth_*`, `test_acc_*`, `test_rtn*`, `test_ses.py` and `test_ses_openapi.py`. The draft routes' paths and behavior are re-asserted by `test_a_draft_is_not_a_session_and_the_draft_route_keeps_its_path`, and `test_last_time_ignores_deleted_drafts_other_members_and_other_exercises` keeps proving last-time after the deletes this task introduces.

## Persisted data

No phase changes the schema or transforms stored data, so all four declare `changes_data: false`. The delete phase writes `deleted_at` on existing finished rows at runtime, a column that exists at `0003_catalog_routines`, the same kind of write T06 makes. Existing data is exercised because every test builds its sessions through the real `start`, `save` and `finish` routes (and sets `started_at` directly in the database for ordering), then lists, reads and deletes them.

## Phase list

Goal: implement `GET /api/sessions` per Decisions 1 to 4.

Parts:
- `app/history/schemas.py`: `HistoryItem`, `HistoryPage {items, next_cursor}`.
- `app/history/service.py`: `list_sessions(db, member, cursor)` with the visibility filter of Decision 2, keyset paging, the grouped sets/volume query and cursor encode/decode.
- `app/history/router.py` and `app/main.py`: the router and its inclusion.
- Tests in `tests/test_his.py`: newest first across days with routine, duration, sets and volume (HIS-001); more than 20 sessions, some sharing the same `started_at`, page through `next_cursor` with no gaps or repeats; only the member's finished, non-deleted sessions appear, never drafts; no session is 401 and a malformed cursor 422.

Review dependencies: none (new package; only reads workouts helpers and models).

## Phase detail

Goal: implement `GET /api/sessions/{session_id}` per Decisions 5 and 6.

Parts:
- `schemas.py` and `service.py`: `session_detail(db, member, session_id)` using the same visibility filter, built on `ordered_exercises` and `ordered_sets`, with per-exercise and total volume.
- `router.py`: the route, documenting 404.
- Tests: completed sets in order, volume per exercise, notes, offsets on timestamps (HIS-002); another member's session, a deleted one, a draft and an unknown UUID all 404 with identical bodies (HIS-003); `GET` and `DELETE /api/sessions/draft` still reach the draft routes.

Review dependencies: `list`, which creates the package, filter and files it extends.

## Phase delete

Goal: implement `DELETE /api/sessions/{session_id}` per Decisions 7 and 8.

Parts:
- `service.py`: `delete_session(db, member, session_id)` with the conditional update.
- `router.py`: the route, `204` and `404`.
- Tests: the session is present in list, detail and last-time before the call and absent from all three after the 204, with `last_performed_at` in the routines list falling back to the previous session (HIS-004); no session cookie is 401 and a missing origin or CSRF header is 403 with the session still present; a second delete, another member's session and a draft are 404 and change nothing.

Review dependencies: `list` and `detail`, which define the visibility filter and files it uses.

## Phase contract

Goal: vendor the frozen contract and prove the OpenAPI document describes the routes. Parts: copy `contracts/history-api.md` byte for byte from `fitos-docs` at `b8d757e` (sha256 `a57781c314c1b1c3365197ea252811f5229d8a03d4cd51bd74df70ea6bf40fd0`), add its `contracts.lock` entry with that revision and hash in the format of the existing entries, and add `tests/test_his_openapi.py` asserting `get` on `/api/sessions` (200), `get` on `/api/sessions/{session_id}` (200, 404) and `delete` on it (204, 404).

Review dependencies: `list`, `detail` and `delete`, whose routes it describes.

## Verification parts

| Case | Test | Contribution |
| --- | --- | --- |
| HIS-001 | `tests.test_his::test_finished_sessions_are_listed_newest_first` | list order and item figures; the web half is in T07/fitos-web |
| HIS-002 | `tests.test_his::test_the_detail_shows_exercises_and_sets` | detail sets, volume per exercise, notes |
| HIS-003 | `tests.test_his::test_another_member_s_or_a_deleted_session_is_not_found` | 404 for another member's and deleted sessions |
| HIS-004 | `tests.test_his::test_deleting_a_session_needs_confirmation` | (weekly figures are asserted by T08) nothing is deleted before `DELETE`; 204 afterwards excludes the session from history and last-time; weekly figures are T08's; the dialog is web-manual |
