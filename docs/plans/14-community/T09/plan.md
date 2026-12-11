# T09 fitos-backend: pin community-api at 608fd4b

Shared context. Adapts T01, T02, T03, T04, T05 and T07 (implemented, not reopened) to decision D35 (2026-12-11, product owner): `community-api` revision 608fd4b is text only; it states that reporting answers 201 also when a block exists in either direction (the backend already does this, T05) and that the 12-month audit retention is assumed by propose 15. No behavior change, no persisted data, no migration, one supporting test (phase report_with_block), no product code.

Audit: the only backend artifacts tied to the contract are `contracts/community-api.md` and `contracts.lock`. `tests/test_com.py` reads the contract text in `test_there_are_no_followers_feed_search_or_messages` (route tables and the profile-lookup sentence) but does not pin a revision or sha; no other test under `tests/` mentions community-api or 608fd4b. The new revision is expected not to alter the route tables, so that test keeps passing; if it does fail after the sync, that is a finding, not a hand fix.

Impact and regression: documentation of existing behavior only. Review finding COM-042 (no test of the D35 clause) is answered by the supporting test below. The full backend suite must pass unchanged.

## Phase contracts

Sync `contracts/community-api.md` and `contracts.lock` to revision 608fd4b through the helper at implement time (the contract points of COM-006, COM-024, COM-012, COM-053 and COM-042); no hand edits. Independent of any other phase. Task parts: every assigned case (COM-001 to COM-011, COM-024 to COM-035, and the rest of T03, T04, T05 and T07) is covered by its existing linked test in `tests/test_com.py`, unchanged; the phase link is `test_there_are_no_followers_feed_search_or_messages`, which reads the vendored contract.

## Phase report_with_block

Supporting test, not linked to a case in `propose.yaml` (decided by the coordinator after the plan-verifier finding on COM-042; the proposal is untouched). Add `test_a_report_is_filed_even_when_a_block_exists_in_either_direction` to `tests/test_com.py`, right after `test_a_report_is_filed`, using the existing `block` and `report` helpers: (1) ana blocks bea and ana reports bea answers 201; (2) dan blocks cris and cris (the blocked one) reports dan answers 201 (a second pair, because a repeat report of the same target answers 409); (3) an unknown handle answers 404; two reports are stored, for bea and dan. No product code changes: `reports.create` never filtered blocks. It also supplements COM-042 in the plan's phase `test_links`; task part COM-042 keeps `test_a_report_is_filed`. Independent of the contracts phase.
