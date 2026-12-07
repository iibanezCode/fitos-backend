# T08 fitos-backend: Weekly progress and today's sessions

## Audit

The base is the T07 integration merge on `develop` (`bbc8578`). `app/history` owns `GET/DELETE /api/sessions[/{id}]`; `history.service.visible()` is the shared filter (`finished_at` not null, `deleted_at` null), `rounded()` rounds a `Decimal` half up to two decimals and `duration()` gives whole seconds. A finished session is the former draft row, with only completed sets kept (T06), and `deleted_at` exists since `0003_catalog_routines`, so T07's soft delete and this task need no migration. `Member.timezone` (IANA name, default `Europe/Madrid`) is validated on `PUT /api/me/profile`; `tzdata` is already in `requirements.txt`, so `zoneinfo` resolves every name on any platform. Timestamps are stored UTC; SQLite returns them naive, so `clock.aware` is applied to values read back, and comparisons against aware UTC bounds already work (T07's cursor does it). Tests fake time through `fake_clock` (patches `clock.now`), build sessions through the real `start`, `save` and `finish` routes and set `started_at` directly in the database when they need a given instant.

Contract owned by this task (`contracts/progress-api.md` in `fitos-docs`, frozen in the proposal at revision `b8d757e`, sha256 `a7592747fd140c987e4c55c219f1e71171c6f4db187bb6d793fb846f4f30f823`, not yet vendored here): `GET /progress/week` answers `200 {week_start, week_end, sessions, volume_kg}` for the current Monday-to-Sunday week in the member's timezone, volume being the sum of `weight_kg × reps` of completed sets, with no target and no streak; `GET /sessions/today` answers `200 [{id, started_at, routine_name, duration_s}]` for the member's current local day; both `401` without a session. A session belongs to the week (and day) of its `started_at` in the member's current timezone (D17).

Cases: HIS-005 to HIS-011, all Backend/Automated. Rules: HIS-R02, D13 (a timezone change recalculates weeks at read time, so nothing is stored), D17 (`started_at`, not the finish time), D08 (no target, no streak).

Structural hazard: `GET /api/sessions/today` shares the prefix of `GET /api/sessions/{session_id}` (UUID), which T07 registered. Routers are matched in registration order, so the progress router must be included before the history router in `app/main.py`; otherwise `today` is a `422 invalid_request`. A test pins this.

## Decisions

1. **New package `app/progress`** (`schemas.py`, `service.py`, `router.py`), prefix `/api`, `current_member` and `csrf_dependency` like the other routers (GET skips the check). It imports `visible`, `rounded` and `duration` from `app.history.service`. `app/history` and `app/models.py` are not edited. `app/main.py` includes the progress router **before** the history router. **confirm** the separate package.
2. **Window.** Take `clock.now()` in the member's `ZoneInfo`, take its local date, go back to Monday, and build local midnight of that Monday and of the next Monday with `datetime(..., tzinfo=zone)`; convert both to UTC. The week is `[start, next_start)` on `started_at`. Working on wall-clock midnights, not "start + 7×24h", keeps DST weeks of 167 or 169 hours correct. An unknown stored zone name falls back to `Europe/Madrid`, the column default. Today uses the same helper with one local day.
3. **Response dates.** `week_start` is the Monday and `week_end` the Sunday as local `YYYY-MM-DD` dates (the contract names the fields but not their format; dates avoid a timestamp that would itself need a zone). **confirm** the date format and that `week_end` is the Sunday, not the next Monday.
4. **Figures.** `sessions` is the count of visible sessions in the window (a session with no stored sets still counts). `volume_kg` is the sum of `weight_kg × reps` over sets with `completed` true, in `Decimal`, rounded with `rounded()` and returned as a JSON number. Counting and summing use one query with an outer join from sessions to exercises and sets, so a set-less session is not dropped and an empty week yields `0` and `0.0` (HIS-010) instead of null. Filtering on `completed` is redundant after finish but makes HIS-006 hold even if a pending row were ever kept.
5. **Today.** Items `{id, started_at, routine_name, duration_s}` for visible sessions with `started_at` in the local day, ordered by `started_at` ascending then `id`, so the Hoy timeline reads top to bottom. The contract states no order. A timestamp exactly at local midnight belongs to the new day (half-open window). Timestamps are timezone-aware UTC like T07. **confirm** ascending order.
6. **Deleted and drafts.** Both routes reuse `visible()`, so a soft-deleted session or a draft never counts (HIS-009; T07 Decision 7 delegated this to T08).
7. **No schema change, no index, no stored week.** D13 asks for recalculation at read time; nothing is cached.

## Impact

New `app/progress/*`, one `include_router` line in `app/main.py` placed before the history include, `contracts/progress-api.md` with its `contracts.lock` entry, new `tests/test_progress.py` and `tests/test_progress_openapi.py`. OpenAPI gains `/api/progress/week` (`get`) and `/api/sessions/today` (`get`). History, workouts, routines, auth, catalog and profile behavior are unchanged; `/api/sessions/{uuid}` still answers as in T07, and a non-UUID other than `today` is still `422`. T08/fitos-web consumes Decisions 3 and 5. `fitos-infra` is untouched.

## Regression

The whole suite keeps passing, in particular `test_his.py` and `test_his_openapi.py` (route order change in `main.py`), `test_ses*`, `test_rtn*`, `test_acc_profile.py` (timezone is read from the same column), `test_migrations` (`0001` to `0004`, unchanged) and `test_health`.

## Persisted data

No phase changes the schema or transforms stored data, so all three declare `changes_data: false`; nothing is written by either route. Existing data is exercised because every test builds sessions through the real `start`, `save`, `finish`, profile and delete routes, pins `started_at` in the database across week and day boundaries, and reads what those rows produce.

## Phase week

Goal: implement `GET /api/progress/week` per Decisions 1 to 4, 6 and 7.

Parts:
- `app/progress/schemas.py` and `service.py`: `local_window(member, days)` (Decision 2) and `week_progress(db, member)` with the combined count/sum query.
- `router.py` and `app/main.py`: the route and its inclusion before the history router.
- Tests in `tests/test_progress.py`: this week's two sessions counted and last week's and next week's ignored, no target or streak keys (HIS-005); 100 kg × 5, 0 kg × 10 and a pending set add 500 kg (HIS-006); a session at Sunday 23:30 Madrid, in winter and in summer time, counts in that week and not the next (HIS-007); the same session after the profile changes to `Europe/Helsinki` moves to the following week (HIS-008); no session this week gives `sessions` 0 and `volume_kg` 0 (HIS-010); no session cookie is 401.

Review dependencies: none (new package; only reads `history.service` helpers and models).

## Phase today

Goal: implement `GET /api/sessions/today` per Decisions 5 and 6.

Parts:
- `service.py`: `todays_sessions(db, member)` on the same window helper; `schemas.py` and `router.py`: item model and route.
- Tests: sessions just before and after local midnight, one in yesterday and one tomorrow, only those of the current local day listed, in ascending order and in a zone other than Madrid (HIS-011); a session finished today and then deleted disappears from both the week figures and today's list, and the week returns to its earlier numbers (HIS-009); no session cookie is 401; `today` is not captured by `/sessions/{session_id}`.

Review dependencies: `week`, which creates the package, the window helper and the router it extends.

## Phase contract

Goal: vendor the frozen contract and prove the OpenAPI document describes the routes. Parts: copy `contracts/progress-api.md` byte for byte from `fitos-docs` at `b8d757e` (sha256 `a7592747fd140c987e4c55c219f1e71171c6f4db187bb6d793fb846f4f30f823`), add its `contracts.lock` entry in the format of the existing ones, and add `tests/test_progress_openapi.py` asserting `get` on `/api/progress/week` and `/api/sessions/today` with `200`.

Review dependencies: `week` and `today`, whose routes it describes.

## Verification parts

| Case | Test | Contribution |
| --- | --- | --- |
| HIS-005 | `tests.test_progress::test_the_week_counts_only_this_weeks_sessions` | window excludes other weeks, no target or streak |
| HIS-006 | `tests.test_progress::test_volume_sums_load_times_reps_of_completed_sets` | 500 kg from 100×5, 0×10 and a pending set |
| HIS-007 | `tests.test_progress::test_sunday_2330_in_madrid_stays_in_that_week` | local week boundary |
| HIS-008 | `tests.test_progress::test_a_timezone_change_recalculates_the_week` | read-time recalculation after a profile change |
| HIS-009 | `tests.test_progress::test_deleting_a_session_updates_both_weekly_figures` | week and today exclude the deleted session |
| HIS-010 | `tests.test_progress::test_an_empty_week_shows_zeros` | zeros, not null |
| HIS-011 | `tests.test_progress::test_today_s_sessions_follow_the_local_day` | local day window |
