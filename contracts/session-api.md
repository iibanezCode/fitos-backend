# Session draft and completion API contract (propose 01, free sessions in propose 04-03)

Authenticated routes under `/api`. Loads are kg, decimals allowed. A member has at most one draft, started from a routine or free. Every draft carries an integer `version` that increases on each accepted save.

## Draft shape

`{id, routine_id, routine_name, free, started_at, version, exercises: [{exercise_id, slug, name, custom, archived, notes, sets: [{weight_kg, reps, target_reps, completed}]}]}`

- `routine_id` is `null` and `free` is `true` for a free draft; `routine_name` is the display name of the draft: the routine's name at the moment the draft started, or the name of the free session.
- The `session` of the finish response is the finished session and always includes `id` (the id the draft had while it lasted), together with `routine_id`, `routine_name`, `finished_at` and its `exercises`; the full shape of a finished session is that of `GET /sessions/{id}` in `history-api`.
- `slug` is `null` for a custom exercise; `name` is the current name of the exercise; `custom` and `archived` describe the exercise.

## Routes

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions/draft` | none | `200 {draft}` or `204` | `401` |
| `POST /sessions/draft` | `{routine_id}` to start from a routine, or `{name?}` (also `{routine_id: null, name?}` or `{}`) to start a free session | `201 {draft}`; from a routine with the routine's exercises and target sets as pending sets; free with no exercises, `free: true`, `routine_id: null` and the name described below | `409 draft_exists {draft}`; `409 routine_archived`; `404` (also for a deleted routine); `422 invalid_start` when both `routine_id` and `name` are sent; `422 invalid_name` |
| `PUT /sessions/draft` | `{base_version, name?, exercises: [{exercise_id, notes?, sets: [{weight_kg, reps, completed}]}], started_at unchanged}` | `200 {draft}` with `version = base_version + 1` | `409 version_conflict {draft}`, the saved draft is kept; `422 unknown_exercise`; `422 exercise_archived {exercise_ids}`; `422 invalid_name`; `422 name_not_editable` |
| `DELETE /sessions/draft` | none | `204` | none |
| `POST /sessions/draft/finish` | `{base_version}` | `201 {session, summary: {duration_s, sets, volume_kg, new_records}}` with `session.id` always present; draft deleted; pending sets dropped | `409 version_conflict {draft}`; `422 no_completed_set`; `422 invalid_set {exercise_index, set_index, reason: "reps" \| "load"}` |
| `GET /exercises/{id}/last-time` | none | `200 {sets: [{weight_kg, reps}], performed_at}` from the latest non-deleted finished session, free or from a routine, or `204` | `404` for an unknown exercise or another member's custom exercise |

## Free sessions

- Starting a free session obeys the same draft rules as starting from a routine: one draft per member, and a start while a draft exists answers `409 draft_exists` with the existing draft, whichever kind either of them is. Two simultaneous starts leave one draft.
- Default name: when `name` is absent or blank after trimming, the name is `Entreno <d> <mon>` with `<d>` the day of the month without leading zero and `<mon>` one of `ene feb mar abr may jun jul ago sep oct nov dic`, from the start instant in the member's current timezone, for example `Entreno 11 dic`. A submitted name is trimmed and must have 1 to 80 characters, otherwise `422 invalid_name`.
- `name` in `PUT /sessions/draft` renames a free draft (same limits; blank is `422 invalid_name`); when omitted the name is unchanged. A draft started from a routine has no editable name: sending `name` answers `422 name_not_editable`.
- A free draft saves exercises and sets exactly as a draft from a routine. The same exercise may appear more than once; each entry is kept in order.
- Exercise ids must be catalog exercises or the member's own; any other id answers `422 unknown_exercise`. An archived exercise cannot be added: `422 exercise_archived {exercise_ids}` for an archived exercise the draft does not already hold; a draft that already holds an archived exercise keeps it and saves normally.
- Finishing is unchanged: at least one completed set, `reps > 0`, `weight_kg >= 0`, pending sets dropped, `409 version_conflict` for a stale version. A free draft with no exercise or no completed set answers `422 no_completed_set`.
- The finished session keeps `routine_id: null` and `routine_name` equal to the draft name; it is a normal finished session for History, `GET /progress/week`, `GET /sessions/today`, the training streak, records, progression, volume and `last-time`: they read finished sessions without looking at `routine_id`.

Completed sets need `reps > 0` and `weight_kg >= 0`.

`new_records` is `[{exercise_id, name, weight_kg, reps}]`: an exercise whose heaviest completed set of load above zero in the finished session beats the record held by the member's earlier non-deleted finished sessions, free or from a routine, with a heavier load or the same load and more reps. An exercise with no earlier completed set of load above zero never reports a record. The list is empty when nothing is beaten.
