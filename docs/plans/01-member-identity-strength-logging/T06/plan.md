# T06 fitos-backend: Finish rules, summary and last time

## Audit

The base is `develop` after T05 (`36c9267`). `app/workouts` (`schemas.py`, `service.py`, `router.py`) owns `GET/POST/PUT/DELETE /api/sessions/draft`. A draft is a `workout_sessions` row with `draft_of = member.id` (unique index), an integer `version` (server default 1), `finished_at` and `deleted_at` null; its `workout_session_exercises` and `workout_session_sets` carry `weight_kg` (`Numeric(7,2)`), `reps`, `completed` and a nullable `target_reps`. The save already uses one conditional `UPDATE ... WHERE id, draft_of, version = :base_version` and checks the row count; a zero count rolls back and answers `404 not_found` if the draft is gone or `409 version_conflict` carrying `jsonable_encoder(detail(...))` through `conflict()`. `ApiError(status, code, **extra)` renders `{error: {code, **extra}}`; schema violations are `422 invalid_request`. Routers use prefix `/api`, `current_member` and `csrf_dependency`. `contracts/session-api.md` is already vendored at `b8d757e` (sha256 `bea6e634...562c7d`, in `contracts.lock`) and already lists finish and last-time, so the contract files do not change. `tests/test_ses_openapi.py` currently asserts that finish and last-time are absent; that assertion is T05's handover and must change here. There are no history or progress routes yet (T07, T08), and no migration is needed: every column T06 uses exists since `0004_session_drafts`.

Contract rows owned by this task: `POST /sessions/draft/finish` with `{base_version}` answering `201 {session, summary: {duration_s, sets, volume_kg}}` (draft deleted, pending sets dropped), `409 version_conflict {draft}`, `422 no_completed_set`, `422 invalid_set {exercise_index, set_index, reason: "reps" | "load"}`; and `GET /exercises/{id}/last-time` answering `200 {sets: [{weight_kg, reps}], performed_at}` from the latest non-deleted finished session, or `204`. Completed sets need `reps > 0` and `weight_kg >= 0`.

Cases: SES-010 to SES-016, all Backend/Automated (SES-010 is a contract case whose web half belongs to T06/fitos-web). Rules come from SES-R03 and SES-R04's last-time clause; D17 puts a session on its `started_at` (used by T07/T08, not here) and D23 fixed the pending-set shape. The proposal review snapshot lists T06/fitos-backend as derived-affected only through T05.

## Decisions

1. **A finished session is the draft row, finished in place.** Finish sets `finished_at = clock.now()` and `draft_of = NULL` on the same row, so the id the member held becomes the session id and `GET /sessions/draft` answers 204 afterwards ("the draft is deleted" means no draft remains). This is the handover recorded in T05 Decision 2. `routine_id`, `routine_name` and `started_at` are kept. **confirm**.
2. **Order of checks.** (a) no draft: `404 not_found`; (b) `base_version` differs from the stored version (below or above): `409 version_conflict` with the saved draft, nothing changes (SES-015, so a stale finish never reports a validation error about data it has not seen); (c) validation on the stored draft; (d) the atomic write. The body `{base_version}` is a strict integer at least 1; any other body is `422 invalid_request`.
3. **Validation.** Only sets with `completed = true` are examined, in stored exercise and set order, using the indexes of the stored draft (before anything is dropped). If none is completed: `422 no_completed_set`. The scan is a single pass in stored order and the first offending set wins: for each completed set, `reps` null or below 1 gives `422 invalid_set {exercise_index, set_index, reason: "reps"}`, otherwise `weight_kg` null gives `reason: "load"` (a completed set must have a load; 0 is valid, SES-013). A later set with bad reps therefore never outranks an earlier set with no load. The error body is `{error: {code: "invalid_set", exercise_index, set_index, reason}}` through `ApiError` extras. Zero reps can be stored in a draft because save accepts 0 to 1000 (T05 Decision 7).
4. **Atomic write.** One conditional `UPDATE workout_sessions SET finished_at, draft_of = NULL, version = version + 1 WHERE id = ? AND draft_of = ? AND version = :base_version`, row count checked. Only when it is 1 are pending sets deleted and the rest renumbered, all in the same transaction, then one commit. When it is 0 the transaction is rolled back and the draft is read again: gone gives `404 not_found`, otherwise `409 version_conflict` with it, exactly like save. A finish racing a save or a discard therefore either wins whole or changes nothing.
5. **Pending sets and empty exercises are dropped.** Sets with `completed = false` are deleted; an exercise left with no completed sets is deleted too, and positions of the surviving exercises and sets are renumbered from 0 in their original order. The finished session then holds only completed sets (SES-014). `target_reps` is kept on surviving sets and not exposed. **confirm** the removal of empty exercises.
6. **Summary.** `sets` is the number of completed sets; `volume_kg` is the sum of `weight_kg × reps` over them computed in `Decimal` and returned as a JSON number rounded half up to two decimals (a zero-load set adds 0); `duration_s` is `finished_at - started_at` in whole seconds, floored, never negative. SQLite returns naive datetimes for `DateTime(timezone=True)` columns, so `clock.aware` is applied to every stored timestamp that is read back (`started_at` and `finished_at` in the session response, the subtraction for `duration_s`, and `performed_at` in last-time); a value built in memory by finish (`clock.now()`) is already aware. Tests assert the serialized timestamps carry an offset. No personal records: out of scope for 01.
7. **Session shape.** The contract leaves `session` open. This task returns `{id, routine_id, routine_name, started_at, finished_at, exercises: [{exercise_id, slug, name, notes, sets: [{weight_kg, reps}]}]}` in stored order with completed sets only and loads as numbers, matching the draft encoding; T07's history detail extends it with volume per exercise. **confirm**.
8. **Last time.** `GET /api/exercises/{exercise_id}/last-time` selects the member's session with `finished_at` not null and `deleted_at` null that contains the exercise, newest by `finished_at` (ties by `id`), and answers `200 {sets: [{weight_kg, reps}], performed_at: clock.aware(finished_at)}` with that exercise's sets in position order; if the exercise appears twice in that session the first occurrence in position order is used. Anything else, including an unknown exercise id and a drafts-only history, is an empty `204`, because the contract lists no failure; a non-UUID id is `422 invalid_request`. Drafts never count (`finished_at` null). **confirm** `finished_at` as "newest" and `performed_at`.
9. **Layout.** Both routes live in `app/workouts/router.py`, inside the router that already carries `csrf_dependency` and `current_member`; the catalog router's `GET /exercises` is unaffected. New code goes in `service.py` (`finish`, `last_time`) and new response models in `schemas.py` (`FinishRequest`, `FinishedSessionResponse`, `SummaryResponse`, `FinishEnvelope`, `LastTimeResponse`). `app/routines/snapshot.py`, `app/models.py` and the Alembic versions are not edited.

## Impact

`app/workouts/{schemas,service,router}.py` gain two routes and their models; `tests/test_ses.py` gains the SES-010 to SES-016 tests and the extra tests below; `tests/test_ses_openapi.py` changes its absence assertions. OpenAPI gains `/api/sessions/draft/finish` (`post`) and `/api/exercises/{exercise_id}/last-time` (`get`). T07 reads finished rows (`finished_at` set, `deleted_at` null, only completed sets) and T08 aggregates them; the draft routes, auth, routines, catalog and profile behavior are unchanged. `fitos-infra` is untouched. T06/fitos-web consumes the finish and last-time contract and Decisions 3, 6 and 7.

## Regression

The whole suite keeps passing: `test_health`, `test_migrations` (`0001` to `0004`), `test_security`, `test_mailer`, `test_auth_*`, `test_acc_*`, `test_rtn*` and the T05 tests in `test_ses.py` and `test_ses_openapi.py`. The only T05 evidence edited is the absence assertions of `test_openapi_describes_every_draft_route`, which T05 documented as temporary. T04's tests that create several unfinished sessions for one member keep working because nothing here changes `start_from_routine`.

## Persisted data

No phase changes the schema or transforms stored data, so all three declare `changes_data: false`. Finish does write rows at runtime: it updates one existing draft row and deletes some of its set and exercise rows, the same kind of write save already does. It only reads columns that exist at `0004_session_drafts`. Existing data is exercised by `test_finish_drops_pending_sets_and_empty_exercises_in_order`, which finishes drafts created through the T05 routes and `start_from_routine`, and `test_last_time_ignores_deleted_drafts_other_members_and_other_exercises`, which reads rows made by `start_from_routine` and updated directly in the database (finished, deleted).

## Phase finish

Goal: implement `POST /api/sessions/draft/finish` per Decisions 1 to 7 and 9.

Parts:
- `schemas.py`: `FinishRequest {base_version}`, the finished session and summary models and `FinishEnvelope {session, summary}`.
- `service.py`: `finish(db, member, data)` runs the checks in Decision 2, validation of Decision 3, the conditional update and cleanup of Decision 4 and 5, and builds the summary of Decision 6. It reuses `current_draft`, `ordered_exercises`, `ordered_sets` and `conflict`.
- `router.py`: `POST /sessions/draft/finish`, status 201, documenting 404, 409 and 422.
- Tests in `tests/test_ses.py`, with helpers `start`, `read`, `payload`, `save` and `member_client`, completing sets through the save route.

Review dependencies: none (new code only; it reads T05's helpers, which are not changed in this task).

## Phase last-time

Goal: implement `GET /api/exercises/{exercise_id}/last-time` per Decision 8.

Parts:
- `schemas.py`: `LastTimeResponse {sets, performed_at}`.
- `service.py`: `last_time(db, member, exercise_id)` returns the latest matching finished session's sets or `None`.
- `router.py`: the route, `204` on `None`.
- Tests in `tests/test_ses.py`; finished sessions come from the finish route, and deleted ones from setting `deleted_at` in the database since the delete route is T07.

Review dependencies: `finish`, because it reads sessions produced by finish and shares `schemas.py` and `router.py`.

## Phase contract

Goal: update `tests/test_ses_openapi.py`. `test_openapi_describes_every_draft_route` keeps the four draft methods but drops the absence assertions; the new `test_openapi_describes_finish_and_last_time` checks `post` on `/api/sessions/draft/finish` with 201, 404, 409 and 422 responses and `get` on `/api/exercises/{exercise_id}/last-time` with 200 and 204. The vendored contract and `contracts.lock` already match the frozen revision and are verified by the existing contract checks.

Review dependencies: `finish` and `last-time`, whose routes it describes.

## Verification parts

Each case has one automated test with the classname and name already recorded in the frozen proposal (`tests.test_ses`). The web half of SES-010 belongs to T06/fitos-web, and SES-014's History and Progreso figures are checked there only as far as this repo can: the finished session, its summary and the stored rows, since the history and weekly routes arrive in T07 and T08.

| Case | Test | Contribution |
| --- | --- | --- |
| SES-010 | `test_finishing_returns_the_summary` | Draft with completed sets finishes: 201, `summary.duration_s` equals the clock advance, `sets` and `volume_kg` match the arithmetic, the session id equals the draft id, `GET /sessions/draft` is 204 afterwards |
| SES-011 | `test_a_session_without_completed_sets_is_blocked` | A fresh draft (all pending) and a draft emptied by save both give 422 `no_completed_set`, and the draft is unchanged with version intact |
| SES-012 | `test_a_completed_set_with_zero_reps_blocks_completion` | A completed set with 0 reps (and one with null reps) gives 422 `invalid_set` with `reason: reps` and its exercise and set indexes taken from the draft, and nothing is finished |
| SES-013 | `test_a_zero_load_set_completes_and_adds_zero_volume` | A completed set with load 0 and 10 reps finishes with volume 0 and one set, next to a loaded set that adds its product |
| SES-014 | `test_pending_sets_never_reach_history_or_progreso` | A draft with completed and pending sets: the response session and the stored rows hold only completed sets, summary sets and volume ignore the pending ones, and an exercise with only pending sets disappears |
| SES-015 | `test_finishing_a_stale_draft_conflicts` | A save from another device raises the version; finishing with the old base_version gives 409 `version_conflict` with the saved draft and no session is finished |
| SES-016 | `test_ltima_vez_uses_the_latest_finished_session` | Two finished sessions with the same exercise: the newest one's sets and `performed_at` are returned; with none, 204 |

Extra phase tests: `test_finish_validates_in_order_and_changes_nothing_on_failure` (load reason for a completed set without load, reps before load within one set, an earlier no-load set outranking a later zero-rep set, no mutation), `test_finish_drops_pending_sets_and_empty_exercises_in_order` (positions renumbered, targets kept, existing data), `test_finish_loses_a_race_with_a_save_or_a_discard` (the version is bumped or the draft discarded between check and update using the patching approach of `test_a_racing_start_answers_draft_exists`, giving 409 or 404 with no session), `test_finish_needs_a_session_the_csrf_header_and_a_draft` (401, 403, 404, 422 on a bad body), `test_finish_does_not_touch_another_member_s_draft`, `test_last_time_ignores_deleted_drafts_other_members_and_other_exercises` and `test_last_time_needs_a_session`.
