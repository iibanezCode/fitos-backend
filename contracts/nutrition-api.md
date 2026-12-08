# Nutrition API contract (propose 10a)

Authenticated routes under `/api`. Every route answers `401` without a session. Values are decimals computed in code from unrounded inputs and serialized as JSON numbers with at most four decimals; only the web rounds for display (kcal whole numbers, macros and fiber one decimal with a Spanish comma).

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /nutrition/foods?q=` | optional name filter, case-insensitive | `200 [{id, name, basis, kcal, protein, carbs, fat, fiber, serving_size, source}]` ordered by name, own foods only; `basis` is `g` or `ml`, values are per 100 of the basis, `fiber` and `serving_size` are `null` when absent, `source` is `manual` | `401` |
| `POST /nutrition/foods` | `{name, basis, kcal, protein, carbs, fat, fiber?, serving_size?}` | `201` the food | `422 {code, fields}` for a blank name, a missing required macro or a negative value |
| `PATCH /nutrition/foods/{id}` | any of the create fields | `200` the food | `404`, `422` |
| `DELETE /nutrition/foods/{id}` | none | `204`; entries already logged keep their snapshot | `404` |
| `GET /nutrition/meals` | none | `200 [{id, name, position}]`; the four defaults Desayuno, Comida, Cena, Snacks are created on first read | `401` |
| `POST /nutrition/meals` | `{name}` | `201` the label at the end | `422 max_labels` with eight labels |
| `PATCH /nutrition/meals/{id}` | `{name?, position?}` | `200 [labels]` | `404`, `422` |
| `DELETE /nutrition/meals/{id}` | none | `204` for a label without entries | `409 label_has_entries`, `404` |
| `POST /nutrition/entries` | `{date, meal_id, food_id, quantity, unit}` with `unit` in `g`, `ml`, `serving` | `201 {id, date, meal_id, name, source, quantity, unit, kcal, protein, carbs, fat, fiber}` using the food's values at that moment | `422 future_date`, `422 invalid_quantity` (zero, negative, unit not matching the basis, `serving` without a serving size), `404` for a food or label of another member |
| `POST /nutrition/entries/quick` | `{date, meal_id, label?, kcal, protein, carbs, fat, fiber?}` | `201` as above with `source: manual_quick`, no food and `coherence_warning` true when kcal differ more than 20 % from 4·protein + 4·carbs + 9·fat | `422` for kcal not above zero or a negative macro, `422 future_date` |
| `PATCH /nutrition/entries/{id}` | `{quantity?, meal_id?}` | `200` the entry recomputed from its own snapshot | `404`, `422` |
| `DELETE /nutrition/entries/{id}` | none | `204` | `404` |
| `GET /nutrition/day?date=` | optional local `YYYY-MM-DD`; today in the member's timezone when omitted | `200 {date, readonly, meals: [{meal_id, name, entries: [...]}], totals}` where `readonly` is true for a future date and `totals` is `{kcal, protein, carbs, fat, fiber, fiber_partial}` or `null` with no entries; `fiber` is `null` when no entry has it and `fiber_partial` is true when some entries lack it | `422` for an invalid date |

An entry belongs to the local `date` the member chose. A date after today in the member's current timezone is a future date. Entries of another member and foods of another member answer `404`.
