# Catalog and routines API contract (propose 01, lifecycle in propose 05)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /exercises?q=` | `q` matches the Spanish name, case-insensitive | `200 [{id, slug, name}]` (muscle group and equipment are not exposed) | none |
| `GET /routines?archived=` | `archived=true` lists archived routines, otherwise only active ones | `200 [{id, name, exercise_count, last_performed_at \| null}]` ordered most recently performed first, then by name; deleted routines never appear | `401` |
| `POST /routines` | `{name, notes?, exercises: [{exercise_id, target_sets, target_reps, notes?}]}` in order, at least one | `201 {routine}` | `422` |
| `GET /routines/{id}` | none | `200 {routine}` with `archived: boolean`; an archived routine can be read | `404` (also for another member's or a deleted routine) |
| `PUT /routines/{id}` | same body as create | `200 {routine}`; affects only sessions started afterwards | `404`; `409 routine_archived`; `422` |
| `POST /routines/{id}/duplicate` | none | `201 {routine}`: a new active routine named `<name> (copia)` (the name is cut to 255 characters), with the same notes and ordered exercises; also allowed for an archived routine | `404` |
| `POST /routines/{id}/archive` | none | `200 {routine}` with `archived: true`; repeating it is not an error; a draft already started from it is untouched | `404` |
| `POST /routines/{id}/restore` | none | `200 {routine}` with `archived: false`; repeating it is not an error | `404` |
| `DELETE /routines/{id}` | none | `204`; the routine is deleted from an active or archived state and no longer reachable; finished sessions and a draft already started from it keep their `routine_name` and sets | `404` |

Names are not unique. Starting a draft from an archived routine is rejected by `POST /sessions/draft` (see the session contract). Archived and deleted routines are not offered to the assistant. There is no restore for a deleted routine.
