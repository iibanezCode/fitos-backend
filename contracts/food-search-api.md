# Food search API contract (propose 10de)

Open Food Facts (OFF) search, barcode lookup and saving a product as the member's own food. Authenticated routes under `/api`; every route answers `401` without a session and the `POST` requires the CSRF token like the rest of nutrition. Products and codes are public data, but every route is member-scoped: the member's own foods are never read or written by another member. Values are decimals serialized as JSON numbers with at most four decimals; only the web rounds for display.

## OFF access (backend only)

The backend calls the public OFF API; the web never calls OFF.

| Setting | Default | Meaning |
| --- | --- | --- |
| `FITOS_OFF_BASE_URL` | `https://world.openfoodfacts.org` | Base URL of the OFF API. Compose passes it through with this default; tests and local fakes override it. |
| `FITOS_OFF_USER_AGENT` | `FitOS/0.1 (self-hosted; Open Food Facts client)` | Sent as `User-Agent` on every OFF request. No cookie, no authorization header and no member identifier is ever sent. |
| `FITOS_OFF_TIMEOUT_SECONDS` | `5` | Total time allowed for one attempt. |

Requests:

- Product: `GET {base}/api/v2/product/{code}.json?fields=code,product_name,brands,quantity,serving_quantity,nutriments`; `status` 1 is found and `status` 0 is not found.
- Search: `GET {base}/cgi/search.pl?search_terms={q}&search_simple=1&action=process&json=1&page={page}&page_size=20&fields=code,product_name,brands,quantity,serving_quantity,nutriments`. The query matches names and brands.
- Only the query text or the barcode digits leave the server.

Resilience, applied to both calls:

- An attempt that times out, fails to connect or answers `5xx` is retried once after 1 second. After the retry fails, the failure count `n` of consecutive failed calls grows by one and the backend refuses to call OFF for `min(5 × 2^(n-1), 60)` seconds (5, 10, 20, 40, 60). During that wait every request answers `503` at once with the remaining seconds, without calling OFF. A successful call resets `n` to zero.
- An answer `429` is never retried. The backend refuses to call OFF for the `Retry-After` seconds of the answer (30 when absent or invalid, at most 300) and does not change `n`.
- A failure is always `503 off_unavailable`; a result that could not be fetched is never returned as an empty list or as not found.
- Time comes from the application clock so tests can advance it.

Caching:

- A found product is cached for 24 hours by `code`, shared by all members, and served with `cached: true` while younger than 24 hours; a cache entry of 24 hours or more is refetched. A stale entry is never served when OFF fails.
- A product that was not found is not cached.
- Searches are never cached and never write to the product cache.

## Product

The same shape is returned by the lookup and in the search items.

`{code, name, brand, basis, kcal, protein, carbs, fat, fiber, serving_size, complete, missing, coherence_warning, source_url, attribution, saved_food_id}` where:

- `code`: the barcode digits.
- `name`: `product_name` trimmed and cut to 120 characters, never empty (see Products without a name). `brand`: the first entry of `brands`, trimmed and cut to 120, or `null`.
- `basis`: `ml` only when the product `quantity` text ends in a number followed by `ml`, `cl` or `l` (any letter case; the number may be separated from the unit by spaces and may use a comma or a point as decimal separator, such as `330 ml`, `1 l`, `33 cl` or `1,5L`); any other text, such as a word ending in `l`, a unit with no number or an absent `quantity`, gives `g`. Values are per 100 of the basis.
- `kcal`, `protein`, `carbs`, `fat`, `fiber`: `energy-kcal_100g`, `proteins_100g`, `carbohydrates_100g`, `fat_100g` and `fiber_100g`, each a number of zero or more, or `null` when absent or not a valid number. There is no conversion from kJ.
- `serving_size`: `serving_quantity` when above zero, otherwise `null`.
- `complete`: true when `kcal`, `protein`, `carbs` and `fat` are all present; `missing` lists the absent ones among `kcal`, `protein`, `carbs`, `fat` in that order and is empty when complete. `fiber` and `serving_size` never make a product incomplete.
- `coherence_warning`: true only when the four values are present and `|kcal − (4·protein + 4·carbs + 9·fat)|` is more than 20 % of `kcal` (the rule of quick entries); false otherwise. It never blocks anything.
- `source_url`: `https://world.openfoodfacts.org/product/{code}`.
- `attribution`: `Datos de Open Food Facts (ODbL)`.
- `saved_food_id`: the id of the member's food saved from this code, or `null`.

## Routes

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /nutrition/off/products/{code}` | `code` of 8, 12, 13 or 14 digits | `200 {…product, cached}` with `cached` true when served from the 24-hour cache | `422 invalid_barcode` for any other text, with no OFF request; `404 product_not_found`; `503 off_unavailable` |
| `GET /nutrition/off/search?q=&page=` | `q` trimmed, 2 to 100 characters; `page` an integer from 1, default 1 | `200 {query, page, page_size, total, has_more, items: [product]}` where `page_size` is 20, `total` is the count OFF reports, `has_more` is `page × 20 < total` and `items` keeps OFF's order and may be empty | `422 invalid_query`, `422 invalid_page`, each with no OFF request; `503 off_unavailable` |
| `POST /nutrition/foods/off` | `{code, overrides?}` where `overrides` may hold `name`, `basis`, `kcal`, `protein`, `carbs`, `fat`, `fiber`, `serving_size` | `201` the food as in `nutrition-api` with `source: off`, `brand` and `barcode` | `422 invalid_barcode`; `404 product_not_found`; `409 food_exists {id}`; `422 invalid_food {fields}`; `503 off_unavailable` |

Products without a name: a product whose `product_name` is absent or blank after trimming is treated as not found, with the same answer as an unknown code: the lookup answers `404 product_not_found`, it is not cached, it is not offered and it cannot be saved (`POST /nutrition/foods/off` answers `404 product_not_found`, even when `overrides` carry a `name`). Search items omit a product with no code or no `product_name`; `total` is still OFF's count.

`503` body, in the common error envelope: `{"error": {"code": "off_unavailable", "reason", "retry_after_s"}}`, with the same value in the `Retry-After` header, where `reason` is `timeout` (no answer in time or no connection), `rate_limited` (OFF answered `429`) or `error` (`5xx` or an unreadable answer) and `retry_after_s` is the whole seconds left of the wait, at least 1.

## Saving a product as the member's food

`POST /nutrition/foods/off` fetches the product by `code` itself (from the 24-hour cache when fresh, otherwise from OFF); the server never trusts product values sent by the client. The food is made from the product values, then each key of `overrides` replaces the matching value, and the result is validated with the rules of `POST /nutrition/foods` (name 1 to 120 characters after trimming, `basis` `g` or `ml`, the four macros required and not negative, `fiber` and `serving_size` optional). A missing macro that is not in `overrides` is a `422 invalid_food` listing the field; nothing is saved. A food needs a corrected value for every missing macro before it can exist.

- The food is a local copy owned by the member: `source: off`, `brand` and `barcode` of the product, and the member can edit or delete it with `PATCH` and `DELETE /nutrition/foods/{id}`. Editing the copy never changes the cached product or OFF, and `source`, `brand` and `barcode` stay.
- A member has at most one copy per `barcode`: a second save of the same code answers `409 food_exists {id}` with the id of the first. Another member saving the same code gets their own copy.
- Later changes in OFF never rewrite a saved copy.
- Logging a copy creates an entry like any other food, with `source: manual` and the snapshot of the copy at that moment.
- A food with `source: off` cannot be a recipe ingredient (`422 invalid_ingredients`).

## Tests and fixtures

No test calls the real OFF. Backend and web tests use recorded or synthetic fixtures of the product and search answers (an injected HTTP transport on the backend, mocked `fetch` on the web). Synthetic fixtures use the codes `8410000001013` (Avena integral, 372 kcal, 13.5 g protein, 58.7 g carbohydrates, 7 g fat, 10 g fiber, serving 40 g, quantity `500 g`), `8410000001020` (Galletas de avena, 480 kcal, 6 g protein, no carbohydrates, no fat, so incomplete), `8410000001037` (Bebida de avena, quantity `1 l`, 46 kcal, 1 g protein, 6.7 g carbohydrates, 1.5 g fat) and `8410000001044` (900 kcal with 10 g, 10 g and 5 g).
