# Assistant API contract (propose 12bc)

Authenticated routes under `/api`. Every route answers `401` without a session and `403 assistant_disabled` when `FITOS_AI_ASSISTANT_ENABLED` is not `true`, except `GET /ai/status`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /ai/status` | none | `200 {enabled, provider, configured}`; never the key | `401` |
| `POST /ai/conversations` | none | `201 {id}` | `403` |
| `GET /ai/conversations` | none | `200 [{id, title, last_message_at}]` newest first, where `title` is the first 60 characters of the first message, set by the server; conversations without messages are not listed; runs the expiry sweep | `403` |
| `GET /ai/conversations/{id}` | none | `200 {id, messages: [message]}` in order | `404` |
| `DELETE /ai/conversations/{id}` | none | `204`, deleting its messages and all its actions in any status | `404` |
| `POST /ai/conversations/{id}/messages` | `{text}` of 1 to 2000 characters after trimming | `200 {message}` or `200 {degraded: {code, message}}` where the user turn is not stored; `code` is one of `missing_api_key`, `quota_exhausted`, `invalid_api_key`, `provider_unavailable`, `invalid_configuration`, `provider_error`; `message` is a constant Spanish text | `404`, `409 turn_in_progress`, `422` |
| `GET /ai/actions/{id}` | none | `200 {id, type, status, payload}` | `404` |
| `POST /ai/actions/{id}/discard` | none | `204`, status `discarded`, nothing else written | `404`, `409 already_resolved` |
| `POST /ai/actions/{id}/accepted` | `{resource_id}` | `204`, status `accepted`; informational, the write already happened through the owning route | `404`, `409 already_resolved` |

`message` is `{id, role, text, range, facts, sources, refusal, action}`:
- `range` is `{from, to}` local dates, at most 90 days, not after today, or `null`.
- `facts` is `[{label, value, unit}]` computed by the read tools this turn. Every number in `text` MUST appear in `facts` or in `range`; otherwise the reply is discarded as `provider_error`.
- `sources` is `[{kind, id|date}]` with `kind` in `workout` or `nutrition_day`, rebuilt from server data.
- `refusal` is `medical` or `null`; with `medical` the text is the constant refusal and `facts`, `sources` and `action` are empty.
- `action` is `null` or `{id, type, status, payload}`.

Read tools are an allowlist the server executes: `workout_summary(from, to)`, `nutrition_summary(from, to)`, `find_food(query)` over the member's foods and `find_exercise(query)` over the seeded catalog. The model never chooses the member. An invalid range returns `invalid_range` to the model.

Action types are only `log_meal` and `create_routine`. Payloads are rebuilt by the server:
- `log_meal`: `{date, meal_id, entries: [{food_id, name, quantity, unit, kcal, protein, carbs, fat, fiber}], unmatched: [text]}` with values computed in code.
- `create_routine`: `{name, exercises: [{exercise_id, name, sets, reps}], rejected: [text]}` with 1 to 10 exercises, 1 to 10 sets and 1 to 100 reps.

Status values are `pending`, `accepted` and `discarded`. Provider timeouts default to 15 seconds for planning and 30 seconds for answering, with no retries.
