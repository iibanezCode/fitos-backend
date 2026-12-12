# Progress API contract (propose 01, extended by 08ab, cardio in propose 07, weight goal in nature-overhaul)

Authenticated routes under `/api`. Weights are kg and waist is cm, decimals allowed; the web converts for display. Dates are local `YYYY-MM-DD` dates in the member's current timezone. Every other member's data answers `404`, and every route answers `401` without a session.

## Weekly figures and today (propose 01)

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /progress/week` | none | `200 {week_start, week_end, sessions, volume_kg}` for the current Monday-to-Sunday week in the member's timezone, where `week_start` is the Monday and `week_end` the Sunday; `sessions` counts strength and cardio sessions; volume is the sum of `weight_kg × reps` of completed sets of strength sessions and a cardio session adds nothing to it; no target and no streak | `401` |
| `GET /sessions/today` | none | `200 [{id, started_at, routine_name, kind, duration_s, distance_km}]` for the member's current local day, strength and cardio sessions together, ordered by `started_at` ascending and then by `id`; `distance_km` is `null` for strength and for cardio without distance | `401` |

A session belongs to the week of its `started_at` in the member's current timezone.

## Body measurements (08a)

A measurement is `{id, date, weight_kg, waist_cm, note}`: `weight_kg` is required, from 20.0 to 500.0 with at most one decimal; `waist_cm` is optional (`null`), from 30.0 to 300.0 with at most one decimal; `note` is optional (`null`), at most 200 characters; `date` is not after the member's local today. A member has at most one measurement per date.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /measurements` | none | `200 {items: [measurement]}` for the last 90 local days ending today, newest date first | none |
| `POST /measurements` | `{date, weight_kg, waist_cm?, note?}` | `201 measurement` | `409 measurement_exists {id}`; `422 invalid_measurement {fields: [{field, code}]}` with code `required`, `range`, `decimals`, `too_long` or `future_date` |
| `PUT /measurements/{id}` | `{date, weight_kg, waist_cm?, note?}` replaces the measurement | `200 measurement` | `404`; `409 measurement_exists {id}` when `date` belongs to another measurement; `422 invalid_measurement` |
| `DELETE /measurements/{id}` | none | `204` | `404` |
| `GET /progress/body` | none | `200 {from, to, count, latest, change_kg, trend, trend_window_days, waist_chart, delta_14d_kg, goal}` | none |

`GET /progress/body` describes the window of the last 90 local days (`from` to `to`):

- `count`: measurements in the window.
- `latest`: `{date, weight_kg, waist_cm}` of the measurement with the most recent date overall, or `null`; it is not the most recently created row.
- `trend`: `[{date, weight_kg}]` ascending, or `null`. A point exists for a measurement date only when the measurements of the 7 days ending that date number at least three, and then it is their mean; otherwise the 14 days ending that date are used under the same minimum; otherwise there is no point for that date. `trend` is `null` when no point exists. A trend is never drawn from two measurements. Values are rounded to one decimal.
- `trend_window_days`: `7` when every trend point used the 7-day window, `14` when any used the 14-day window, `null` without trend.
- `change_kg`: the last trend value minus the first trend value, rounded to one decimal, or `null` without at least two trend points.
- `waist_chart`: `true` only when at least three measurements in the window have `waist_cm`.
- `delta_14d_kg`: the latest weight minus the earliest weight among the measurements of the 14 local days ending today, rounded to one decimal, or `null` when fewer than three measurements fall in those 14 days.

## Weight goal (nature-overhaul)

A member has at most one weight goal and no goal history. `weight_kg` follows the measurement rule: from 20.0 to 500.0 with at most one decimal. The goal keeps a starting weight: `start_kg` is the weight of the latest measurement (most recent date overall) at the moment the goal is first set, and `set_on` is that local date. Changing an existing goal keeps `start_kg` and `set_on`; only removing the goal and setting a new one takes a new start. The start is a stored value: editing or deleting measurements later never changes it.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `PUT /body/goal` | `{weight_kg}` | `200 {weight_kg, start_kg, set_on}` | `409 no_measurements` when the member has no measurement; `422 invalid_goal {fields: [{field, code}]}` with code `required`, `range` or `decimals`; nothing is saved on failure |
| `DELETE /body/goal` | none | `204`, also when there is no goal | none |

`goal` of `GET /progress/body` is `null` without a goal, otherwise `{weight_kg, start_kg, set_on, remaining_kg, progress, reached}`:

- The current weight is the last `trend` value, or the `latest` weight when `trend` is `null`. With no measurement at all, `remaining_kg` and `progress` are `null` and `reached` is `false`.
- The goal is a loss when `weight_kg` is below `start_kg` and a gain when it is above. `reached` is true when the current weight is at or below the goal for a loss, at or above it for a gain, and always when `weight_kg` equals `start_kg`.
- `remaining_kg` is the absolute difference between the current weight and the goal, rounded to one decimal, and `0` when reached.
- `progress` is `(start_kg − current) / (start_kg − weight_kg)` clamped to `0`–`1` and rounded to two decimals, and `1` when reached.
- There is no projected date, prediction or expected-progress band.

## Weekly session target and streak (08b)

The weekly session target is an integer from 1 to 14, default 3. It is stored with the Monday from which it applies. A week uses the target in effect on its Monday: the latest stored target whose Monday is not after it, or 3.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /training/target` | none | `200 {sessions_per_week, next}` where `sessions_per_week` is the target of the current week and `next` is `{sessions_per_week, effective_from}` for a change not yet in effect, or `null` | none |
| `PUT /training/target` | `{sessions_per_week}` | `200` same body as `GET`; the change applies from the next Monday and the current week keeps its target; a second change before that Monday replaces the first | `422 invalid_target` for a value that is not an integer from 1 to 14 |
| `GET /progress/training` | none | `200 {week_start, week_end, sessions, volume_kg, active_days, target, streak}` | none |

`GET /progress/training` repeats `week_start`, `week_end`, `sessions` and `volume_kg` of `GET /progress/week`, adds `active_days` (distinct local days with a session of either kind this week), `target` (`sessions_per_week` and `next` as above) and `streak {current_weeks, best_weeks}`:

- A week is complete when its Sunday has passed; the current week never counts and its progress is `sessions` against `target`.
- A complete week is met when its sessions, strength and cardio together, reach the target of that week.
- `current_weeks` is the number of consecutive met weeks ending at the last complete week, and `0` when that week was not met. `best_weeks` is the longest run of consecutive met weeks. Weeks before the first session count as not met.
- Deleting a session, changing the timezone or changing the target recompute both numbers from the remaining data at the next read; past weeks never take a later target.

## Records and charts (08b)

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /progress/records` | none | `200 {exercises, best_session, longest_streak_weeks}` | none |
| `GET /progress/exercises` | none | `200 [{exercise_id, name}]` ordered by name, for strength exercises with a completed set in the last 12 weeks; a cardio exercise is never listed | none |
| `GET /progress/exercises/{exercise_id}` | none | `200 {exercise_id, name, points: [{session_id, date, top_weight_kg, top_reps, volume_kg}]}` ascending by date over the last 12 weeks, empty `points` when none | `404` for an unknown exercise and for a cardio exercise |
| `GET /progress/volume` | none | `200 {weeks: [{week_start, sessions, volume_kg}]}` for the last 12 weeks including the current one, ascending, with `0` for a week without strength sessions; `sessions` and `volume_kg` count strength sessions only, so a week with only cardio is a week without sessions here and the route is unchanged by cardio | none |

- `exercises` of `GET /progress/records` is `[{exercise_id, name, weight_kg, reps, date}]` ordered by name, one entry per exercise with at least one completed set of load above zero in a non-deleted finished session. The entry is the heaviest such set; a tie goes to more reps and then to the earlier date. No estimated one-rep max.
- `best_session` is `{session_id, routine_name, volume_kg, date}` for the non-deleted finished session with the highest volume (ties go to the earlier date), or `null`.
- `longest_streak_weeks` equals `streak.best_weeks`.
- `top_weight_kg` and `top_reps` of a progression point are the heaviest completed set of that exercise in the session with the same tie rule; `volume_kg` is the volume of that exercise in the session. Only completed sets of non-deleted finished sessions count in every route.

## Cardio (propose 07)

Cardio sessions are finished sessions of `kind: "cardio"` (see `history-api` and `session-api`). They count in `sessions` of `GET /progress/week` and `GET /progress/training`, in `active_days`, in the weekly target and in the streak; they never add volume, records or exercise progression, and strength figures and charts are not switched to cardio at any range.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /progress/cardio` | none | `200 {weeks: [{week_start, sessions, duration_s, distance_km}], sessions, duration_s, distance_km}` | `401` |

- `weeks` covers the last 12 weeks including the current one, ascending, Monday-to-Sunday weeks in the member's timezone; a session belongs to the week of its `started_at`.
- `sessions` of a week counts its non-deleted finished cardio sessions and is `0` for a week without any. `duration_s` is the sum of the entry durations of those sessions and `distance_km` the sum of the distances of the entries that have one, rounded to two decimals; each is `null` when there is nothing to add (no cardio session, or no entry with a distance): a missing figure is never zero.
- The top-level `sessions`, `duration_s` and `distance_km` are the same sums over the 12 weeks, with the same `null` rules.
- Distances are kilometers whatever the member's weight unit. Pace is not part of this route.
- Deleting a cardio session removes it from every figure at the next read.
