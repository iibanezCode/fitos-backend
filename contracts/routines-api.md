# Catalog and routines API contract (propose 01, lifecycle in propose 05, custom exercises and routines from a session in propose 04-03, cardio routines in propose 07)

Authenticated routes under `/api`. The exercise picker, the library and the custom exercises are defined in `exercises-api`; `GET /exercises?q=` lives there.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /routines?archived=` | `archived=true` lists archived routines, otherwise only active ones | `200 [{id, name, kind, exercise_count, last_performed_at \| null}]` ordered most recently performed first, then by name; deleted routines never appear | `401` |
| `POST /routines` | `{name, kind?, notes?, exercises: [...]}` in order, at least one; `kind` is `"strength"` (default) or `"cardio"`; a strength item is `{exercise_id, target_sets, target_reps, notes?}` and a cardio item is `{exercise_id, target_duration_s?, target_distance_km?, notes?}` | `201 {routine}` | `422` (also `unknown_exercise`, `exercise_archived`, `wrong_kind`, `invalid_kind`, `invalid_target`) |
| `GET /routines/{id}` | none | `200 {routine}` with `archived: boolean`; an archived routine can be read | `404` (also for another member's or a deleted routine) |
| `PUT /routines/{id}` | same body as create; `kind`, when sent, must equal the stored kind | `200 {routine}`; affects only sessions started afterwards | `404`; `409 routine_archived`; `422` (also `unknown_exercise`, `exercise_archived`, `wrong_kind`, `invalid_target`, `kind_not_editable`) |
| `POST /routines/{id}/duplicate` | none | `201 {routine}`: a new active routine of the same kind named `<name> (copia)` (the name is cut to 255 characters), with the same notes and ordered exercises and targets; also allowed for an archived routine | `404` |
| `POST /routines/{id}/archive` | none | `200 {routine}` with `archived: true`; repeating it is not an error; a draft already started from it is untouched | `404` |
| `POST /routines/{id}/restore` | none | `200 {routine}` with `archived: false`; repeating it is not an error | `404` |
| `DELETE /routines/{id}` | none | `204`; the routine is deleted from an active or archived state and no longer reachable; finished sessions and a draft already started from it keep their `routine_name` and sets | `404` |
| `POST /sessions/{id}/routine` | `{name?}` | `201 {routine}`: a new active routine built from the finished session, see below | `404` (an unknown, deleted, unfinished or another member's session); `422 invalid_name`; `422 unsupported_kind` for a cardio session |

## Routine shape

`{id, name, kind, notes, archived, exercises: [item]}` where a strength item is `{exercise_id, slug, name, custom, archived, target_sets, target_reps, target_duration_s: null, target_distance_km: null, notes}` and a cardio item is `{exercise_id, slug, name, custom, archived, target_sets: null, target_reps: null, target_duration_s, target_distance_km, notes}`. `kind` is `"strength"` or `"cardio"`, is chosen when the routine is created and never changes, and a routine of the member created before cardio existed is strength. `slug` is `null` for a custom exercise, `custom` and `archived` describe the exercise (not the routine) and the exercise name is always the current one.

## Exercises in a routine

- Every `exercise_id` must be a catalog exercise or one of the member's own exercises; any other id (unknown, or a custom exercise of another member) answers `422 unknown_exercise`.
- An archived exercise cannot be added: `POST /routines` with an archived exercise answers `422 exercise_archived {exercise_ids}`, and so does `PUT /routines/{id}` for an archived exercise the routine does not already list. A `PUT` that keeps an archived exercise the routine already lists is accepted and keeps it.
- Starting a session from a routine that lists an archived exercise is allowed and the draft keeps the exercise; duplicating a routine copies its archived exercises as they are.
- Deleting a routine never deletes or archives a custom exercise.

## Kinds of routine (cardio)

- A routine is of one kind. A strength routine accepts only strength exercises and a cardio routine only cardio exercises (`kind` in `exercises-api`); any other exercise answers `422 wrong_kind {exercise_ids}`. A `kind` that is neither value answers `422 invalid_kind`, and a `PUT` with another kind than the stored one answers `422 kind_not_editable`.
- Every item of a cardio routine has `target_duration_s`, an integer from 60 to 86400, or `target_distance_km`, from 0.01 to 1000 with at most two decimals, and at least one of them; an item with neither, or with a value out of range, answers `422 invalid_target {item_index, fields: [{field, code}]}` with `code` `required` (neither target), `range` or `decimals`. The same cardio exercise may appear in more than one item. A target is a goal shown in the logger and never a requirement to finish.
- A cardio item has no sets or reps and a strength item has no duration or distance target; the shape above states each as `null` where it does not apply.
- Starting a session from a cardio routine (`POST /sessions/draft`, see `session-api`) creates a cardio draft with one entry per item, in order, carrying the targets of the item; a strength routine starts a strength draft as before. The lifecycle (duplicate, archive, restore, delete) is the same for both kinds, and the archived-exercise rules above apply to cardio exercises as well.
- `POST /sessions/{id}/routine` is only for strength sessions: a finished cardio session answers `422 unsupported_kind`.

## Routine from a session (`POST /sessions/{id}/routine`)

Allowed for any non-deleted finished strength session of the member, free or from a routine; the web offers it in the finish summary of a free session.

- `name` is trimmed; when absent or blank the name of the session (`routine_name`) is used; a name above 255 characters is cut to 255 only when it comes from the session, and answers `422 invalid_name` when submitted.
- Items follow the session exercises in the stored order, one item per session exercise (an exercise done twice gives two items, as the editor allows). `target_sets` is the number of completed sets of that session exercise (a finished session holds completed sets only), limited to 20; `target_reps` is the `reps` of its first set, limited to 100; `notes` is the session exercise note cut to 500 characters, and the routine `notes` is `null`.
- Archived exercises of the session are accepted. The routine is created active with `last_performed_at: null`.
- The session is unchanged: its `routine_id` stays as it was (`null` for a free session) and nothing links it to the new routine. Repeating the request creates another routine; names are not unique.

Names are not unique. Starting a draft from an archived routine is rejected by `POST /sessions/draft` (see the session contract). Archived and deleted routines are not offered to the assistant. There is no restore for a deleted routine.
