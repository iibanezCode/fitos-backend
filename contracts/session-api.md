# Session draft and completion API contract (propose 01)

Authenticated routes under `/api`. Loads are kg, decimals allowed. A member has at most one draft. Every draft carries an integer `version` that increases on each accepted save.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions/draft` | none | `200 {draft}` or `204` | `401` |
| `POST /sessions/draft` | `{routine_id}` | `201 {draft}` with the routine's exercises and target sets as pending sets | `409 draft_exists {draft}`; `409 routine_archived`; `404` (also for a deleted routine) |
| `PUT /sessions/draft` | `{base_version, exercises: [{exercise_id, notes?, sets: [{weight_kg, reps, completed}]}], started_at unchanged}` | `200 {draft}` with `version = base_version + 1` | `409 version_conflict {draft}`, the saved draft is kept |
| `DELETE /sessions/draft` | none | `204` | none |
| `POST /sessions/draft/finish` | `{base_version}` | `201 {session, summary: {duration_s, sets, volume_kg, new_records}}`; draft deleted; pending sets dropped | `409 version_conflict {draft}`; `422 no_completed_set`; `422 invalid_set {exercise_index, set_index, reason: "reps" \| "load"}` |
| `GET /exercises/{id}/last-time` | none | `200 {sets: [{weight_kg, reps}], performed_at}` from the latest non-deleted finished session, or `204` | none |

Completed sets need `reps > 0` and `weight_kg >= 0`.

`new_records` is `[{exercise_id, name, weight_kg, reps}]`: an exercise whose heaviest completed set of load above zero in the finished session beats the record held by the member's earlier non-deleted finished sessions, with a heavier load or the same load and more reps. An exercise with no earlier completed set of load above zero never reports a record. The list is empty when nothing is beaten.
