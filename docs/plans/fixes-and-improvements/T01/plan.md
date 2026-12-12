# T01 · Report with a block in either direction answers 201 (fitos-backend)

## Audit and base

Plan for T01 of `fixes-and-improvements` at revision 3d947bf of the proposal (the first plan, built on cbc794a, was discarded by the review) on `fitos-backend` `develop` at `b8abd3a0cdcd4865957973c27781c80cc5a14d7d`. Case: COM-079 (requirement COM-R06). No contracts, migration or schema change; no product decision is reopened.

Code read: `app/community/reports.py` (`create`), `app/community/profiles.py` (`seen_by`, `relation`), `app/community/blocks.py` usage, `app/community/router.py` (`POST /community/reports`), and `tests/test_com.py` (helpers `named`, `block`, `report`, `stored_reports`, `audit_events`, `add_notifications`, and the existing `test_a_report_is_filed_even_when_a_block_exists_in_either_direction`).

Audit finding: `reports.create` does not check blocks. `profiles.seen_by` returns None when a block exists in either direction, so the snapshot is stored as null (what the reporter could see, as the community-api contract defines it); the report is still stored open and audited. The revised COM-079 (proposal review 3d947bf) states exactly this: each report is stored open with its audit and a null snapshot. The existing test covers one block per direction between four different members and checks neither snapshot, audit nor notifications, nor the ana/bea scenario. So the case needs its own test; production code does not change.

## Decisions of this plan

1. One test, named exactly as in the proposal: `tests.test_com` `test_a_report_is_filed_with_a_block_in_either_direction`. No parametrization. The existing test is left untouched.
2. Scenario as the case states it: members `ana` and `bea`. `ana` blocks `bea`; `ana` reports `bea` (201). Then the block is undone and `bea` blocks `ana`; `bea` reports `ana` (201). Both reports are stored open, each with its audit event `report_created`, and neither member has notifications created by the reports.
3. The snapshot assertion is that `snapshot` is null in both reports, as the revised case says. `reports.py` behaviour is not changed.
4. If the test exposes a real defect in `reports.create`, the fix is limited to `app/community/reports.py`, which is why it is in the phase paths.

## Impact and dependencies

Only `tests/test_com.py` is expected to change; `app/community/reports.py` is listed in case the test uncovers an unrelated defect. No other repo is touched. The task has no dependencies.

`review_depends_on` is `[]`: there is a single phase.

## Regression and verification

Suite `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`); the whole backend suite must keep passing, in particular the existing `test_a_report_is_filed*` tests in `tests/test_com.py`. The verification part of COM-079 links the new test, which must appear literally in the JUnit. No persisted data is changed by a migration: the phase declares `changes_data: false`; the test writes through the public API on a database that already contains the members and blocks it creates.

## Phase report_with_block

Add `test_a_report_is_filed_with_a_block_in_either_direction` to `tests/test_com.py` next to the other report tests, using the existing helpers. Steps: create `ana` and `bea`; `block(ana, 'bea')` is 204; `report(ana, 'bea', 'harassment')` is 201 and returns an id; unblock, `block(bea, 'ana')` is 204; `report(bea, 'ana', 'spam')` is 201. Assert two stored reports in order with `state == 'open'`, the reported handles `bea` and `ana`, `stored.snapshot is None` for both reports, two `report_created` audit events, and no notification rows for either member (via the `notices` helper). Expected result: it passes with no production change.
