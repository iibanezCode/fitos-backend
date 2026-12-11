# T10 fitos-backend: pin nutrition-api and food-search-api

Shared context. Addresses T04 (implemented, not reopened) per finding fitos-backend-T04-Fea1737765ee0460ba2bf9f8a03d5d850 (decision R01, `adapt`). The backend copies of `nutrition-api` (lock 337f60c) and `food-search-api` (lock 4fa861d) are older than the agreement revisions: nutrition-api 4fa861d (sha f2e5b454...) and food-search-api 99667fe (sha 7125d79e..., R02 states the 503 body inside the error envelope, text-only). No behavior change: `app/errors.py` already answers `{"error": {"code": "off_unavailable", ...}}`. No persisted data, no migration. Notes N01/N02 (basis, unnamed product) are open product questions and are not touched.

Audit: only `tests/test_nut_openapi.py` pins the nutrition-api lock; no test pins the food-search-api revision (grep of tests for the old and new revisions and `food-search`). The contract-copy test for the lock also checks the sha256 of the copy.

Impact and regression: contract markdown and lock only plus one test constant pair. Full backend suite must pass; OFF-R07 is covered by the OFF-031 test already in `tests/test_off.py`.

## Phase contracts

Copy `contracts/nutrition-api.md` and `contracts/food-search-api.md` from fitos-docs at the agreement revisions and update their `contracts.lock` entries (revision and sha256), using the helper's sync. Update `test_the_lock_pins_the_nutrition_contract` to revision 4fa861d6146c2bf0a74ab11de914810007ccd8c4 and sha256 f2e5b4549a894d75efa1b778f80af089ad7c5677570d54ec2e62283a637b468c. Independent of any other phase.

Task parts: the nine cases of T04 (OFF-024..OFF-031, OFF-014) are covered by their existing automated tests, unchanged; no test is added except the repin above.
