# Session history API contract (propose 01, free sessions in propose 04-03, cardio in propose 07)

Authenticated routes under `/api`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions?cursor=` | none | `200 {items: [{id, started_at, routine_name, free, kind, duration_s, sets, volume_kg, distance_km, pace_s_per_km}], next_cursor}` newest first, strength and cardio sessions together; the client groups by week or month in the member's timezone | `401` |
| `GET /sessions/{id}` | none | `200 {session}` with `id`, `kind`, `routine_id` (`null` for a free session), `routine_name`, `free`, `started_at`, `finished_at`, `duration_s`, `sets`, `volume_kg`, `distance_km`, `pace_s_per_km`, `exercises` and `entries`; exercise names are the current names | `404` (also deleted or another member's) |
| `DELETE /sessions/{id}` | none | `204`; weekly figures, the cardio figures and last-time no longer include it | `404` |

`kind` is `"strength"` or `"cardio"`. `routine_name` is the display name of the session: the name of the routine at the moment the session started, or the name given to a free session, `Entreno <d> <mon>` or `Cardio <d> <mon>` by default. `free` is `true` exactly when the session was started without a routine. It applies in the same way to `routine_name` in the records and today's-sessions responses of `progress-api`.

## Strength session

`duration_s` is the time between start and finish, `sets` the completed sets and `volume_kg` their volume; `distance_km` and `pace_s_per_km` are `null`; `exercises` is `[{exercise_id, slug, name, custom, archived, notes, volume_kg, sets: [{weight_kg, reps}]}]` and `entries` is `[]`.

## Cardio session

- `duration_s` is the sum of the durations of its entries, not the time between start and finish. `sets` and `volume_kg` are `null`: a cardio session has no sets and no volume, and a missing figure is never zero.
- `distance_km` is the sum of the distances of the entries that have one, rounded to two decimals, or `null` when none has. `pace_s_per_km` is the total duration of the entries that have a distance divided by their total distance, rounded to whole seconds, or `null` without distance; the pace is calculated at read time and never stored.
- `exercises` is `[]` and `entries` is `[{exercise_id, slug, name, custom, archived, duration_s, distance_km, avg_hr, notes, pace_s_per_km}]` in the stored order, `pace_s_per_km` being that entry's duration divided by its distance (rounded to whole seconds) or `null` without distance, and `distance_km`, `avg_hr` and `notes` `null` when not given.
- A cardio session is listed, grouped and deleted like any other session; its row shows the duration and, when there is distance, the distance and the pace instead of volume.

Timestamps are UTC ISO 8601; grouping and dates are derived at read time from the member's current timezone.
