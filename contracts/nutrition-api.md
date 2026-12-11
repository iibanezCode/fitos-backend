# Nutrition API contract (proposes 10a, 10bc and 10de)

Authenticated routes under `/api`. Every route answers `401` without a session. Values are decimals computed in code from unrounded inputs and serialized as JSON numbers with at most four decimals; only the web rounds for display (kcal whole numbers, macros and fiber one decimal with a Spanish comma).

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /nutrition/foods?q=` | optional name filter, case-insensitive | `200 [{id, name, basis, kcal, protein, carbs, fat, fiber, serving_size, source, brand, barcode}]` ordered by name, own foods only; `basis` is `g` or `ml`, values are per 100 of the basis, `fiber` and `serving_size` are `null` when absent, `source` is `manual` or `off` (a local copy of an Open Food Facts product), `brand` and `barcode` are `null` for a manual food | `401` |
| `POST /nutrition/foods` | `{name, basis, kcal, protein, carbs, fat, fiber?, serving_size?}` | `201` the food with `source: manual`, `brand` null and `barcode` null | `422 {code, fields}` for a blank name, a missing required macro or a negative value |
| `PATCH /nutrition/foods/{id}` | any of the create fields; `source`, `brand` and `barcode` are never changed | `200` the food, a copy with `source: off` staying `off` | `404`, `422` |
| `DELETE /nutrition/foods/{id}` | none | `204`; entries already logged keep their snapshot | `404`, `409 food_in_recipe {recipes}` listing the names of the member's recipes that use it |
| `GET /nutrition/meals` | none | `200 [{id, name, position}]`; the four defaults Desayuno, Comida, Cena, Snacks are created on first read | `401` |
| `POST /nutrition/meals` | `{name}` | `201` the label at the end | `422 max_labels` with eight labels |
| `PATCH /nutrition/meals/{id}` | `{name?, position?}` | `200 [labels]` | `404`, `422` |
| `DELETE /nutrition/meals/{id}` | none | `204` for a label without entries | `409 label_has_entries`, `404` |
| `POST /nutrition/entries` | `{date, meal_id, food_id, quantity, unit}` with `unit` in `g`, `ml`, `serving` | `201 {id, date, meal_id, name, source, quantity, unit, kcal, protein, carbs, fat, fiber}` using the food's values at that moment | `422 future_date`, `422 invalid_quantity` (zero, negative, unit not matching the basis, `serving` without a serving size), `404` for a food or label of another member |
| `POST /nutrition/entries/quick` | `{date, meal_id, label?, kcal, protein, carbs, fat, fiber?}` | `201` as above with `source: manual_quick`, no food and `coherence_warning` true when kcal differ more than 20 % from 4·protein + 4·carbs + 9·fat | `422` for kcal not above zero or a negative macro, `422 future_date` |
| `PATCH /nutrition/entries/{id}` | `{quantity?, meal_id?}` | `200` the entry recomputed from its own snapshot | `404`, `422` |
| `DELETE /nutrition/entries/{id}` | none | `204` | `404` |
| `GET /nutrition/day?date=` | optional local `YYYY-MM-DD`; today in the member's timezone when omitted | `200 {date, readonly, meals: [{meal_id, name, entries: [...]}], totals, target, remaining}` where `readonly` is true for a future date and `totals` is `{kcal, protein, carbs, fat, fiber, fiber_partial}` or `null` with no entries; `fiber` is `null` when no entry has it and `fiber_partial` is true when some entries lack it | `422` for an invalid date |

An entry belongs to the local `date` the member chose. A date after today in the member's current timezone is a future date. Entries of another member and foods of another member answer `404`.

## Recipes and targets (propose 10bc)

`nutrients` is `{kcal, protein, carbs, fat, fiber, fiber_partial}` with the same rules as `totals`. A recipe is always computed from its ingredients' current foods: the sum of quantity × per-unit values for the batch, divided by `servings` for one serving, from unrounded values. `fiber` is `null` when no ingredient has it and `fiber_partial` is true when some lack it.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /nutrition/recipes` | none | `200 [{id, name, servings, ingredient_count, per_serving}]` ordered by name, own recipes only | `401` |
| `GET /nutrition/recipes/{id}` | none | `200 {id, name, servings, ingredients: [{food_id, name, quantity, unit, nutrients}], batch, per_serving}` | `404` |
| `POST /nutrition/recipes` | `{name, servings, ingredients: [{food_id, quantity, unit}]}` with `unit` in `g`, `ml`, `serving`; one to 30 ingredients; `servings` above zero and at most 100, decimals allowed | `201` the detail | `422 {code, fields}` with `name_required`, `name_taken` (names are unique per member ignoring case), `invalid_servings`, `invalid_ingredients` (none, more than 30, quantity not above zero, unit not matching the food's basis, `serving` without a serving size, a repeated food), `404` for a food of another member |
| `PATCH /nutrition/recipes/{id}` | any of the create fields; `ingredients` replaces the whole list | `200` the detail | `404`, `422` as above |
| `POST /nutrition/recipes/{id}/duplicate` | none | `201` the detail of a copy named `<name> (copia)`, or `<name> (copia 2)` and so on when taken | `404` |
| `DELETE /nutrition/recipes/{id}` | none | `204`; entries already logged keep their snapshot | `404` |
| `POST /nutrition/entries/recipe` | `{date, meal_id, recipe_id, servings}` | `201` an entry as in `POST /nutrition/entries` with `source: manual`, `recipe_id`, `unit: serving`, `quantity` the servings and values the recipe's per-serving values at that moment times the servings | `422 future_date`, `422 invalid_quantity` (servings not above zero), `404` for a recipe or label of another member |
| `GET /nutrition/target` | none | `200 {target}` where `target` is the one active today as `{id, kcal, protein, carbs, fat, fiber, source, effective_from, effective_to, coherence_warning}` with `source: self`, or `null` | `401` |
| `PUT /nutrition/target` | `{kcal, protein, carbs, fat, fiber?}` | `200 {target}` effective from today in the member's timezone; the previous target ends yesterday, and a target already set today is replaced; `coherence_warning` is true when kcal differ more than 20 % from 4·protein + 4·carbs + 9·fat | `422` for kcal not above zero or a negative value |
| `GET /nutrition/targets` | none | `200 [target]` newest first, with `effective_to` null for the active one | `401` |

`GET /nutrition/day` returns `target` as the target active on that date, or `null`; a future date takes the one active today. `remaining` is `null` without a target, otherwise `{kcal, protein, carbs, fat, fiber}` as target minus `totals`, negative when the target is exceeded, using zero for an empty day; `remaining.fiber` is `null` unless both the target and the totals have fiber. Past days keep the target they had; a new target never rewrites them. Recipes and targets of another member answer `404`.

## Open Food Facts copies (propose 10de)

A food saved from Open Food Facts is a local copy owned by the member, created by `POST /nutrition/foods/off` of `food-search-api`. It is listed, edited and deleted like any other food, keeps `source: off`, and carries the `brand` and `barcode` of the product. Logging it uses `POST /nutrition/entries` unchanged: the entry has `source: manual`, the copy's name and the snapshot of its values at that moment, so editing or deleting the copy never rewrites it. A food with `source: off` is not accepted as a recipe ingredient: `POST` and `PATCH /nutrition/recipes` answer `422 invalid_ingredients` for it, as for any food whose `source` is not `manual`. Search and barcode lookup, their errors and the 24-hour cache are in `food-search-api`.
