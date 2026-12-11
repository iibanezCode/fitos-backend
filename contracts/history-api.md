# Session history API contract (propose 01, free sessions in propose 04-03)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions?cursor=` | none | `200 {items: [{id, started_at, routine_name, free, duration_s, sets, volume_kg}], next_cursor}` newest first; the client groups by week or month in the member's timezone | `401` |
| `GET /sessions/{id}` | none | `200 {session}` with `routine_id` (`null` for a free session), `routine_name`, `free`, exercises, completed sets, volume per exercise and notes; exercise names are the current names | `404` (also deleted or another member's) |
| `DELETE /sessions/{id}` | none | `204`; weekly figures and last-time no longer include it | `404` |

`routine_name` is the display name of the session: the name of the routine at the moment the session started, or the name given to a free session. `free` is `true` exactly when the session was started without a routine. It applies in the same way to `routine_name` in the records and today's-sessions responses of `progress-api`, whose shape is unchanged.

Free sessions are listed, grouped, counted and deleted like any other session. Timestamps are UTC ISO 8601; grouping and dates are derived at read time from the member's current timezone.
