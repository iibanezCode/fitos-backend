# T10 fitos-backend: Accredit weekly progress against the clarified progress contract

## Audit

The integrated producer (T08) already serves `GET /api/progress/week` and `GET /api/sessions/today` from `app/progress/`. The review that re-froze the proposal clarified `progress-api` to revision `9aa8f20` (sha256 `93e318f9...`) and added this task to re-accredit T08 against it. The repository copy `contracts/progress-api.md` and its `contracts.lock` entry still name revision `b8d757e` (sha256 `a7592747...`). Two table cells changed and no route or body did:

1. `GET /progress/week`: `week_start` is the Monday and `week_end` the Sunday, both as local `YYYY-MM-DD` dates in the member's timezone.
2. `GET /sessions/today`: items are ordered by `started_at` ascending and then by `id`.

The code already behaves that way: `local_window` in `app/progress/service.py` derives the Monday from the member's local date and `week_end` is `week_start + 6 days`; `todays_sessions` orders by `started_at.asc(), id.asc()`. Existing T08 coverage: `test_progress.py` asserts the exact `week_start`/`week_end` for one Madrid week (`2025-12-29`/`2026-01-04`), a Sunday-end date for Madrid winter and summer, and a Helsinki `week_start`; the today test asserts order only for distinct `started_at` values. Not covered: week dates when the local date differs from the UTC date (a Helsinki member shortly after local midnight), `week_start` being a Monday and `week_end` a Sunday on every weekday, and the `id` tiebreak for sessions with an equal `started_at`.

Cases HIS-005 to HIS-011 are all Backend/Automated and keep the behaviour T08 tested, so no production code is expected to change. The other contracts are untouched (`auth-api` is already at `2342f8e` in the lock from T09).

No persisted data is written: no migration, model or schema change.

## Decisions

1. **Scope.** Contract copy, lock and tests only; `app/` is not edited and no phase lists it. If a new test fails because of production behaviour, the plan is revised and reviewed again before `app/` is touched, and the failure is recorded as a finding, not fixed silently.
2. **New tests.** One new file, `tests/test_progress_contract.py`, groups the tests for what this revision clarified. It reuses the helpers of `tests/test_progress.py` and `tests/test_his.py` (`at`, `finished`, `profile`, `member_client`).
3. **Case links.** Each HIS case is linked to the existing T08 test in `tests.test_progress`, which passes at the tested commit; no duplicate is added. The new tests are phase `test_links`.
4. **Lock check.** The existing `test_contract_copies_match_the_lock` (T09) verifies the new sha without a code change.
5. **Binding links.** `propose.yaml` points its backend links at `tests.test_his.*` names that do not exist; they are provisional (see the proposal notes). The `verification_parts` of this plan, naming the real T08 tests, are the binding links.

## Impact and regression

Only `contracts/progress-api.md`, `contracts.lock` and one new test file change. The full suite keeps passing, in particular `test_progress.py`, `test_progress_openapi.py`, `test_auth_contract.py` (lock test), `test_his.py` and `test_acc_profile.py`.

## Persisted data

No phase changes the schema or transforms stored data, so both declare `changes_data: false`. The new tests build sessions through the real start, save, finish and profile routes and pin `started_at` in the database, so they run against stored rows like T08's.

## Phase contract-sync

Goal: make the vendored contract equal the frozen revision.

- Replace `contracts/progress-api.md` with the file at `fitos-docs` revision `9aa8f20`.
- Update the `progress-api.md` entry of `contracts.lock` to revision `9aa8f20988487be2db5f2702b59d811e334f527c` and sha256 `93e318f9795940f8f0db1ed671911c071034b6b7ba0745585c21df9ec2ca19d4`; leave every other entry as is.
- Verify with `tests/test_auth_contract.py::test_contract_copies_match_the_lock`.

## Phase contract-tests

Goal: pin the two clarifications. Depends on `contract-sync` so the tests are reviewed against the vendored contract.

- `test_week_dates_are_local_calendar_dates_in_the_member_timezone`: set the member timezone to `Europe/Helsinki`; with the clock at Monday 2026-01-05 00:30 Helsinki (Sunday 22:30 UTC) and a session started then, the week is `week_start` `2026-01-05`, `week_end` `2026-01-11` and the session counts; one minute earlier (Sunday 23:59 Helsinki) the week is `2025-12-29` to `2026-01-04`.
- `test_week_runs_monday_to_sunday_on_every_weekday`: for each of seven consecutive days at noon UTC, `week_start` parses as a Monday, `week_end` as a Sunday six days later, and `week_start` is the Monday of that date.
- `test_today_orders_by_started_at_then_id`: three finished sessions on the same local day, two with an identical `started_at`; set in the database in an order different from the expected one; the response lists them by `started_at` ascending, the tied pair by `id` ascending.

## Verification parts

- HIS-005: `test_the_week_counts_only_this_weeks_sessions` returns only the current week's session and volume with exactly the four contract keys.
- HIS-006: `test_volume_sums_load_times_reps_of_completed_sets` gives 500 kg for 100x5, 0x10 and a pending set.
- HIS-007: `test_sunday_2330_in_madrid_stays_in_that_week` keeps the Sunday 23:30 session in its week in winter and summer.
- HIS-008: `test_a_timezone_change_recalculates_the_week` moves the session to the following week under Europe/Helsinki.
- HIS-009: `test_deleting_a_session_updates_both_weekly_figures` removes it from week and today.
- HIS-010: `test_an_empty_week_shows_zeros` returns zero sessions and volume.
- HIS-011: `test_today_s_sessions_follow_the_local_day` lists only the member's local day, in both timezones.
