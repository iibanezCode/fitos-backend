# T13 fitos-backend: pin session-api

Shared context. Addresses T05 and T12 (both implemented, not reopened) per decision D26 (review 2026-12-11, product owner). The backend copy of `session-api` (lock 877ed140) is older than the agreement revision 0d58d41773dfa20d6985034888ef7d8e6ee5b23e (sha256 070d9263059a33ba58c356a4e67bd902b15c32cd4712138847e3e1d464ddc69f). The revision only clarifies in text that `session` in the finish response always includes `id` (with `routine_id`, `routine_name`, `finished_at` and `exercises`). The backend already returns `session.id` (`test_finishing_returns_the_summary`). No behavior change, no persisted data, no migration. D26(b), the deferred Detalle link, does not touch the backend.

Audit: grep of `tests` and `app` for `session-api`, `877ed14` and `0d58d41` finds no test or code pinning the session-api revision; `test_auth_contract::test_contract_copies_match_the_lock` only compares copy and lock, so it keeps passing after the helper's sync. No test is added or changed.

Impact and regression: contract markdown and lock only. The full backend suite must pass. The 16 cases (SES-019 to SES-034) are covered by existing automated tests in `tests/test_ses.py`, unchanged; SES-R05 and SES-R06 regression is covered by them.

## Phase contracts

Copy `contracts/session-api.md` from fitos-docs at 0d58d41 and update its `contracts.lock` entry (revision and sha256) through the helper's sync at implementation (SES-019 carries the `contract` point on session-api); neither is edited by hand. Independent of any other phase.

Task parts: SES-019 to SES-034 each link their existing test in `tests/test_ses.py`. SES-019 additionally carries the session-api contract point, linked to `tests.test_ses::test_a_member_starts_a_free_session`. No test is added.
