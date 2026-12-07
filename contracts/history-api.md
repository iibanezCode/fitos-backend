# Session history API contract (propose 01)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions?cursor=` | none | `200 {items: [{id, started_at, routine_name, duration_s, sets, volume_kg}], next_cursor}` newest first; the client groups by week or month in the member's timezone | `401` |
| `GET /sessions/{id}` | none | `200 {session}` with exercises, completed sets, volume per exercise and notes | `404` (also deleted or another member's) |
| `DELETE /sessions/{id}` | none | `204`; weekly figures and last-time no longer include it | `404` |

Timestamps are UTC ISO 8601; grouping and dates are derived at read time from the member's current timezone.
