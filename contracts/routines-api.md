# Catalog and routines API contract (propose 01, lifecycle in propose 05, custom exercises and routines from a session in propose 04-03)

Authenticated routes under `/api`. The exercise picker, the library and the custom exercises are defined in `exercises-api`; `GET /exercises?q=` lives there.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /routines?archived=` | `archived=true` lists archived routines, otherwise only active ones | `200 [{id, name, exercise_count, last_performed_at \| null}]` ordered most recently performed first, then by name; deleted routines never appear | `401` |
| `POST /routines` | `{name, notes?, exercises: [{exercise_id, target_sets, target_reps, notes?}]}` in order, at least one | `201 {routine}` | `422` (also `unknown_exercise`, `exercise_archived`) |
| `GET /routines/{id}` | none | `200 {routine}` with `archived: boolean`; an archived routine can be read | `404` (also for another member's or a deleted routine) |
| `PUT /routines/{id}` | same body as create | `200 {routine}`; affects only sessions started afterwards | `404`; `409 routine_archived`; `422` (also `unknown_exercise`, `exercise_archived`) |
| `POST /routines/{id}/duplicate` | none | `201 {routine}`: a new active routine named `<name> (copia)` (the name is cut to 255 characters), with the same notes and ordered exercises; also allowed for an archived routine | `404` |
| `POST /routines/{id}/archive` | none | `200 {routine}` with `archived: true`; repeating it is not an error; a draft already started from it is untouched | `404` |
| `POST /routines/{id}/restore` | none | `200 {routine}` with `archived: false`; repeating it is not an error | `404` |
| `DELETE /routines/{id}` | none | `204`; the routine is deleted from an active or archived state and no longer reachable; finished sessions and a draft already started from it keep their `routine_name` and sets | `404` |
| `POST /sessions/{id}/routine` | `{name?}` | `201 {routine}`: a new active routine built from the finished session, see below | `404` (an unknown, deleted, unfinished or another member's session); `422 invalid_name` |

## Routine shape

`{id, name, notes, archived, exercises: [{exercise_id, slug, name, custom, archived, target_sets, target_reps, notes}]}`. `slug` is `null` for a custom exercise, `custom` and `archived` describe the exercise (not the routine) and the exercise name is always the current one.

## Exercises in a routine

- Every `exercise_id` must be a catalog exercise or one of the member's own exercises; any other id (unknown, or a custom exercise of another member) answers `422 unknown_exercise`.
- An archived exercise cannot be added: `POST /routines` with an archived exercise answers `422 exercise_archived {exercise_ids}`, and so does `PUT /routines/{id}` for an archived exercise the routine does not already list. A `PUT` that keeps an archived exercise the routine already lists is accepted and keeps it.
- Starting a session from a routine that lists an archived exercise is allowed and the draft keeps the exercise; duplicating a routine copies its archived exercises as they are.
- Deleting a routine never deletes or archives a custom exercise.

## Routine from a session (`POST /sessions/{id}/routine`)

Allowed for any non-deleted finished session of the member, free or from a routine; the web offers it in the finish summary of a free session.

- `name` is trimmed; when absent or blank the name of the session (`routine_name`) is used; a name above 255 characters is cut to 255 only when it comes from the session, and answers `422 invalid_name` when submitted.
- Items follow the session exercises in the stored order, one item per session exercise (an exercise done twice gives two items, as the editor allows). `target_sets` is the number of completed sets of that session exercise (a finished session holds completed sets only), limited to 20; `target_reps` is the `reps` of its first set, limited to 100; `notes` is the session exercise note cut to 500 characters, and the routine `notes` is `null`.
- Archived exercises of the session are accepted. The routine is created active with `last_performed_at: null`.
- The session is unchanged: its `routine_id` stays as it was (`null` for a free session) and nothing links it to the new routine. Repeating the request creates another routine; names are not unique.

Names are not unique. Starting a draft from an archived routine is rejected by `POST /sessions/draft` (see the session contract). Archived and deleted routines are not offered to the assistant. There is no restore for a deleted routine.
