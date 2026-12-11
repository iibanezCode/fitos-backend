# T11 fitos-backend: liquid basis only after a number, and a product with no name is not found

Shared context. Adapts T01, T02, T04 and T10 (implemented, not reopened) to decision R03 (2026-12-11, product owner) and to `food-search-api` at 8700a03. No persisted data and no migration: the cache table keeps its shape.

Audit: `app/off/product.py` `LIQUID = (ml|cl|l)\s*$` makes any text ending in `l` a liquid ("Pack de papel"); `to_product` keeps a blank name as `''`. All three entry points load a raw product through `app/off/router.py` `load_raw` (lookup by code and `POST /nutrition/foods/off`, which calls `load_raw` then `saved.save`), and search calls `to_product` only after its own name filter. `load_raw` stores the raw product in the cache before any name check. Existing tests fixing the old behavior: `test_a_liquid_product_is_per_100_ml` (still valid, kept). No test pins the food-search-api revision (the only lock test pins nutrition-api, already at 4fa861d). Other tests with `basis: ml` use `quantity: '1 l'`, still a liquid.

Impact and regression: only `to_product`'s basis and the name gate in `load_raw`. OFF-R01 to R07 stay covered by their existing tests, unchanged; the full backend suite must pass.

## Phase rules

1. `LIQUID` becomes `\d\s*(ml|cl|l)\s*$` (case-insensitive, applied to the stripped quantity): a digit, optional space, unit, end of text. «330 ml», «1 l», «33 cl», «1,5L» are liquids; «Pack de papel», «l», no quantity and non-text give `g`.
2. `app/off/product.py` gets `has_name(raw)` (non-blank string `product_name`). `load_raw` raises `404 product_not_found` for a raw product without a name, both for a fresh cache entry (legacy) and for a service answer, and does so before `cache.store`, so a nameless product is never cached and a second lookup calls the service again. Lookup and save both pass through `load_raw`; saving by code with `overrides.name` therefore answers 404 and creates no food. Search is unchanged.
3. Tests in `tests/test_off.py`: keep `test_a_liquid_product_is_per_100_ml` (linked to OFF-011 in the frozen proposal; its assertions stay valid with «1 l») and add `test_only_a_number_followed_by_ml_cl_or_l_is_a_liquid` (OFF-011) covering «330 ml», «1 l», «33 cl», «1,5L» and the non-liquid texts, absent quantity, serving size null for the liquid; add `test_a_product_with_no_name_is_not_found_and_cannot_be_saved` (OFF-053): two consecutive lookups answer 404 `product_not_found` with two service calls and no cache row, a blank-name product likewise, a save with `overrides.name` answers 404 and `/foods` stays empty. The test also seeds an `OffProductCache` row with a nameless product (as `test_saving_needs_the_product_from_the_cache_or_the_service` does) and asserts lookup and save answer 404 from the fresh-cache branch, and runs a search returning the absent-name and the blank-name products and asserts both are left out. The existing `test_a_product_without_a_name_is_saved_only_with_a_name` (nameless save gave 422 then 201) fixes the old behavior and is removed, its scenario folded into the OFF-053 test. The two new test names are the ones linked in the frozen `propose.yaml` (and the task brief), not the D18 title form; OFF-011 lists both the kept and the new test. Other tests are kept.

Task parts: OFF-011 and OFF-053 by the two tests above; the other cases of T01, T02, T04 and T10 by their existing tests, unchanged.

## Phase contracts

Sync `contracts/food-search-api.md` and `contracts.lock` to revision 8700a03 through the helper at implement time (the contract point of OFF-010); no hand edits. Independent of the rules phase (documentation of the same behavior). Task part OFF-010: `test_a_product_is_found_by_its_barcode` stays and passes.
