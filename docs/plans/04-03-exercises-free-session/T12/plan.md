# T12 fitos-backend: pin history-api

Shared context. Addresses T05 (implemented, not reopened) per decision D25 (`adapt`, review 2026-12-11). The backend copy of `history-api` (lock b8d757e) is older than the agreement revision 877ed140cb5cca1624d38586fec707a289180a89 (sha256 b1264b28832c319fd0ab70a454d4840eb575a4f2591ae66ad318306c6d683688), because no point referenced history-api until SES-032 gained a `contract` point (producer backend, consumer web). No behavior change, no persisted data, no migration. Open notes N-01 (Detalle link, D10) and N-02 (shape of `session` in the finish response) are product questions and are not touched.

Audit: git grep of `tests` and `app` for `history-api` and `b8d757e` finds no test or code pinning the history-api revision; `test_auth_contract::test_contract_copies_match_the_lock` only compares copy and lock, so it keeps passing after the helper's sync. No test is added or changed.

Impact and regression: contract markdown and lock only. The full backend suite must pass. The 16 cases of T05 (SES-019 to SES-034) are covered by the existing automated tests in `tests/test_ses.py`, unchanged; SES-R05 and SES-R06 regression is covered by them.

## Phase contracts

Copy `contracts/history-api.md` from fitos-docs at 877ed14 and update its `contracts.lock` entry (revision and sha256) using the helper's sync at implementation; neither is edited by hand. Independent of any other phase.

Task parts: SES-019 to SES-034 each link their existing test in `tests/test_ses.py`. SES-032 additionally carries the history-api contract point, linked to `tests.test_ses::test_history_lists_a_free_session_with_its_name`. No test is added.
