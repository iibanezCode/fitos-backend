# Catalog and routines API contract (propose 01)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /exercises?q=` | `q` matches the Spanish name, case-insensitive | `200 [{id, slug, name}]` (muscle group and equipment are not exposed) | none |
| `GET /routines` | none | `200 [{id, name, exercise_count, last_performed_at \| null}]` ordered most recently performed first, then by name | `401` |
| `POST /routines` | `{name, notes?, exercises: [{exercise_id, target_sets, target_reps, notes?}]}` in order, at least one | `201 {routine}` | `422` |
| `GET /routines/{id}` | none | `200 {routine}` | `404` (also for another member's routine) |
| `PUT /routines/{id}` | same body as create | `200 {routine}`; affects only sessions started afterwards | `404`; `422` |

There is no routine delete, archive or duplicate route in this propose.
