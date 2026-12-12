# T01 · Reverify the modified backend cases (fitos-backend)

## Audit and base

Plan for T01 of `specs-cleanup` on `fitos-backend` `develop` at `c3513108e61646f1052db47302b1855d3823340e`. Cases: DEM-012, NUT-006, NUT-008, NUT-015, NUT-016, NUT-017, NUT-020. The proposal only corrects catalog text; no product behavior, contract, migration or schema changes, and no decision is reopened.

Each case was compared with its spec delta and with the test the proposal point names. All seven named tests already exist with the exact classname and name, one case one test, no parametrization. Reading them against the corrected text:

- DEM-012 (`tests.test_dem`): the test populates an ordinary member with cardio session and routine, runs `--reset` twice, checks no leftover of the old demo member, 11 recreated demo cardio sessions and that the ordinary member snapshot is unchanged. Matches.
- NUT-006 (`tests.test_nut_labels`): four default labels in order. Matches.
- NUT-008 (`tests.test_nut_labels`): the named test checks rename, reorder and isolation from another member, but NOT that existing entries appear under Merienda, which the case now states. That assertion lives only in a differently named test of `tests/test_nut_entries.py`. Gap.
- NUT-015, NUT-016, NUT-017, NUT-020: the tests match the expected text (422 future_date at 23:30 UTC with 1 January accepted; recalculation from snapshot to 370 kcal and the new label; totals drop, 204 and 404; warning for 900 kcal with 10/10/5 g).

## Decisions

1. Existing tests keep their names; no test is renamed or parametrized.
2. The only change is in the named NUT-008 test: before the rename it logs an entry under Snacks on two dates, and after the rename it asserts the day read shows that entry under Merienda (position 2) on both dates. It reuses the helpers of `tests/test_nut_entries.py` (food create, entry logging, day read) already imported through `tests.test_rtn`/nutrition tests, or inline API calls if importing them would cause a cycle.
3. If a reverification fails against the product, the finding is recorded and the task stops; no product fix is made silently.

## Impact and dependencies

Only `tests/test_nut_labels.py` changes. No other repo, no dependencies. `review_depends_on` is `[]`: single phase.

## Regression and verification

Full suite `python -m pytest --junitxml=artifacts/backend-tests.xml` must pass; every linked test must appear literally in the JUnit. The phase declares `changes_data: false`; the tests write through the public API on databases that contain the data they create.

## Phase reverify_cases

Edit `test_labels_are_renamed_and_reordered_for_all_days` in `tests/test_nut_labels.py` to add entries under the Snacks label on two dates before the rename and assert them under Merienda after it. Run the seven linked tests and then the whole suite. The six other parts link their unchanged tests as evidence of reverification.
