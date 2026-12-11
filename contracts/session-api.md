# Session draft and completion API contract (propose 01, free sessions in propose 04-03, cardio in propose 07)

Authenticated routes under `/api`. Loads are kg, decimals allowed. A member has at most one draft, strength or cardio, started from a routine or free. Every draft carries an integer `version` that increases on each accepted save, timer action included. A session is strength or cardio, never both, and its kind is fixed when it starts. Distances are kilometers with at most two decimals whatever the member's weight unit.

## Draft shape

`{id, kind, routine_id, routine_name, free, started_at, version, server_now, exercises: [...], entries: [...]}`

- `kind` is `"strength"` or `"cardio"`. A strength draft has `exercises: [{exercise_id, slug, name, custom, archived, notes, sets: [{weight_kg, reps, target_reps, completed}]}]` and `entries: []`; a cardio draft has `exercises: []` and the entries described under Cardio. `server_now` is the server's UTC instant of the response and is what a client uses to show a running timer, never its own clock.

- `routine_id` is `null` and `free` is `true` for a free draft; `routine_name` is the display name of the draft: the routine's name at the moment the draft started, or the name of the free session.
- The `session` of the finish response is the finished session and always includes `id` (the id the draft had while it lasted), together with `routine_id`, `routine_name`, `finished_at` and its `exercises`; the full shape of a finished session is that of `GET /sessions/{id}` in `history-api`.
- `slug` is `null` for a custom exercise; `name` is the current name of the exercise; `custom` and `archived` describe the exercise.

## Routes

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /sessions/draft` | none | `200 {draft}` or `204` | `401` |
| `POST /sessions/draft` | `{routine_id}` to start from a routine (a strength or a cardio routine; the draft takes its kind), or `{kind?, name?}` (also `{routine_id: null, name?}` or `{}`) to start a free session, `kind` being `"strength"` (default) or `"cardio"` | `201 {draft}`; from a routine with the routine's exercises and target sets as pending sets; free with no exercises or entries, `free: true`, `routine_id: null` and the name described below; from a cardio routine with one idle entry per routine item | `409 draft_exists {draft}`; `409 routine_archived`; `404` (also for a deleted routine); `422 invalid_start` when both `routine_id` and `name` are sent, when `kind` is sent with `routine_id` or when `kind` is neither value; `422 invalid_name` |
| `PUT /sessions/draft` | strength: `{base_version, name?, exercises: [{exercise_id, notes?, sets: [{weight_kg, reps, completed}]}], started_at unchanged}`; cardio: `{base_version, name?, entries: [{exercise_id, duration_s?, distance_km?, avg_hr?, notes?}]}` | `200 {draft}` with `version = base_version + 1` | `409 version_conflict {draft}`, the saved draft is kept; `422 unknown_exercise`; `422 exercise_archived {exercise_ids}`; `422 wrong_kind {exercise_ids}`; `422 draft_kind_mismatch` (`entries` sent to a strength draft or `exercises` to a cardio draft); `422 invalid_entry {entry_index, fields: [{field, code}]}`; `422 timer_running`; `422 invalid_name`; `422 name_not_editable` |
| `DELETE /sessions/draft` | none | `204` | none |
| `POST /sessions/draft/timer` | `{base_version, action: "start" \| "pause" \| "resume", entry_index}` on a cardio draft | `200 {draft}` with `version = base_version + 1` | `404` without a draft; `409 version_conflict {draft}`; `409 invalid_timer_action {draft}`; `422 invalid_entry_index`; `422 draft_kind_mismatch` |
| `POST /sessions/draft/finish` | `{base_version}` | strength: `201 {session, summary: {kind: "strength", duration_s, sets, volume_kg, new_records}}`; cardio: `201 {session, summary: {kind: "cardio", duration_s, distance_km, entries, pace_s_per_km}}`; `session.id` always present; draft deleted; pending sets dropped | `409 version_conflict {draft}`; strength: `422 no_completed_set`, `422 invalid_set {exercise_index, set_index, reason: "reps" \| "load"}`; cardio: `422 no_entries`, `422 invalid_entry {entry_index, fields: [{field, code}]}` |
| `POST /sessions/cardio` | `{name?, started_at?, entries: [{exercise_id, duration_s, distance_km?, avg_hr?, notes?}]}` a finished cardio session logged by hand, without a draft | `201 {session, summary}` with the cardio summary above | `422 no_entries`; `422 invalid_entry {entry_index, fields: [{field, code}]}`; `422 unknown_exercise`; `422 exercise_archived {exercise_ids}`; `422 wrong_kind {exercise_ids}`; `422 invalid_name`; `422 invalid_started_at` |
| `GET /exercises/{id}/last-time` | none | `200 {sets: [{weight_kg, reps}], performed_at}` from the latest non-deleted finished strength session, free or from a routine, or `204` | `404` for an unknown exercise, another member's custom exercise or a cardio exercise |

## Free sessions

- Starting a free session obeys the same draft rules as starting from a routine: one draft per member, and a start while a draft exists answers `409 draft_exists` with the existing draft, whichever kind either of them is. Two simultaneous starts leave one draft.
- Default name: when `name` is absent or blank after trimming, the name is `Entreno <d> <mon>` with `<d>` the day of the month without leading zero and `<mon>` one of `ene feb mar abr may jun jul ago sep oct nov dic`, from the start instant in the member's current timezone, for example `Entreno 11 dic`. A submitted name is trimmed and must have 1 to 80 characters, otherwise `422 invalid_name`.
- `name` in `PUT /sessions/draft` renames a free draft (same limits; blank is `422 invalid_name`); when omitted the name is unchanged. A draft started from a routine has no editable name: sending `name` answers `422 name_not_editable`.
- A free draft saves exercises and sets exactly as a draft from a routine. The same exercise may appear more than once; each entry is kept in order.
- Exercise ids must be catalog exercises or the member's own; any other id answers `422 unknown_exercise`. An archived exercise cannot be added: `422 exercise_archived {exercise_ids}` for an archived exercise the draft does not already hold; a draft that already holds an archived exercise keeps it and saves normally.
- Finishing is unchanged: at least one completed set, `reps > 0`, `weight_kg >= 0`, pending sets dropped, `409 version_conflict` for a stale version. A free draft with no exercise or no completed set answers `422 no_completed_set`.
- The finished session keeps `routine_id: null` and `routine_name` equal to the draft name; it is a normal finished session for History, `GET /progress/week`, `GET /sessions/today`, the training streak, records, progression, volume and `last-time`: they read finished sessions without looking at `routine_id`. Cardio sessions count in the weekly figures, today's sessions, the streak and the target but not in records, progression, volume or `last-time`; see `progress-api`.

Completed sets need `reps > 0` and `weight_kg >= 0`.

## Cardio

A cardio session holds one or more ordered entries; the exercises of its entries are cardio exercises (`kind: "cardio"` in `exercises-api`) and a strength exercise answers `422 wrong_kind {exercise_ids}`, as a cardio exercise does in a strength draft. The other exercise errors are those of strength drafts.

Entry of a cardio draft: `{exercise_id, slug, name, custom, archived, duration_s, distance_km, avg_hr, notes, target_duration_s, target_distance_km, running_since}`:

- `duration_s`: whole seconds counted so far, or `null` for an entry never started or filled in. `distance_km`, `avg_hr` and `notes` are `null` when not given; a missing value is never zero.
- `target_duration_s` and `target_distance_km` come from the routine item of a draft started from a cardio routine and are `null` otherwise.
- `running_since`: the UTC instant at which the timer of the entry last started or resumed, or `null` when the entry is not running. The time shown for a running entry is `duration_s` (or 0) plus the seconds between `running_since` and `server_now`, so it survives closing the tab or opening the draft on another device.

Entry limits, for a draft, a finish and a session logged by hand: `duration_s` an integer from 60 to 86400 (a draft accepts 0 to 86400 or `null` while it lasts and the lower limit applies at finish); `distance_km` optional, from 0.01 to 1000 with at most two decimals; `avg_hr` optional integer from 30 to 250; `notes` optional, trimmed, at most 500 characters, blank is `null`. A violation answers `422 invalid_entry {entry_index, fields: [{field, code}]}` where `field` is `duration_s`, `distance_km`, `avg_hr` or `notes` and `code` is `required` (finish or by hand, no duration), `range`, `decimals` (`distance_km` with more than two decimals), `not_integer` or `too_long`. An entry never carries the pace; the pace is calculated.

Timer: `POST /sessions/draft/timer` stamps the action with the server clock and never trusts a client time. `start` applies to an entry that is not running and whose `duration_s` is `null`; `resume` to an entry that is not running and whose `duration_s` is not `null`; `pause` to a running entry, adds the whole seconds since `running_since` (rounded down, at most up to 86400 in all) to `duration_s` and sets `running_since` to `null`. Any other combination answers `409 invalid_timer_action {draft}` and changes nothing; an `entry_index` outside the entries answers `422 invalid_entry_index`. Starting or resuming an entry while another entry is running pauses the other one in the same save, so at most one entry runs. Every accepted action raises `version` and a stale `base_version` answers `409 version_conflict {draft}` with the saved draft, as for a save.

Saving a cardio draft with `PUT` replaces its entries and, for an entry that is running, keeps the stored `duration_s` and `running_since` whatever the request sends. While any entry is running the list must keep its length and the exercise at each index, otherwise `422 timer_running`; the timer is changed only through the timer route. The member may edit `duration_s` of an entry that is not running, which is how the duration is adjusted by hand after stopping the timer.

Starting: a free cardio draft starts with no entries and the default name `Cardio <d> <mon>` (same format and limits as the free strength name), editable while the draft lasts; a draft from a cardio routine has one idle entry per routine item in order and no editable name. Starting a cardio draft obeys the draft rules above: one draft per member whichever kind either is, and `409 draft_exists {draft}` otherwise.

Finishing a cardio draft stops every running entry as `pause` does, then requires at least one entry (`422 no_entries`) and every entry valid under the limits above, with `duration_s` of at least 60 (`422 invalid_entry`, the first invalid entry). The finished session has `kind: "cardio"`, `routine_id` and `routine_name` as for strength, and the stored entries without `running_since`. The summary has `duration_s`, the sum of the entry durations (not the time between start and finish), `distance_km`, the sum of the distances of the entries that have one or `null` when none has, `entries`, the number of entries, and `pace_s_per_km`, the total duration of the entries that have a distance divided by their total distance, rounded to whole seconds, or `null` without distance. A cardio session never reports `new_records`.

`POST /sessions/cardio` creates a finished cardio session at once without touching the draft, whatever draft the member holds. `started_at` is optional; when absent the session ends now, so `started_at` is now minus the total duration. A given `started_at` must not be more than 30 days in the past and the session, which finishes at `started_at` plus the total duration, must not end in the future (`422 invalid_started_at`). `name` follows the free-session name rules with the default `Cardio <d> <mon>` from `started_at`.

## Records at finish (strength)

`new_records` is `[{exercise_id, name, weight_kg, reps}]`: an exercise whose heaviest completed set of load above zero in the finished session beats the record held by the member's earlier non-deleted finished sessions, free or from a routine, with a heavier load or the same load and more reps. An exercise with no earlier completed set of load above zero never reports a record. The list is empty when nothing is beaten.
