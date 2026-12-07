# Weekly progress API contract (propose 01)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /progress/week` | none | `200 {week_start, week_end, sessions, volume_kg}` for the current Monday-to-Sunday week in the member's timezone, where `week_start` is the Monday and `week_end` the Sunday as local `YYYY-MM-DD` dates; volume is the sum of `weight_kg × reps` of completed sets; no target and no streak | `401` |
| `GET /sessions/today` | none | `200 [{id, started_at, routine_name, duration_s}]` for the member's current local day, ordered by `started_at` ascending and then by `id` | `401` |

A session belongs to the week of its `started_at` in the member's current timezone.
