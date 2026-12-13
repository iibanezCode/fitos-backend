# Exercise library API contract (propose 04-03, cardio in propose 07)

Authenticated routes under `/api`. Every route answers `401` without a session. Loads are not involved here; weights in summaries are kg, decimals allowed, and dates are local `YYYY-MM-DD` dates in the member's current timezone. Timestamps are UTC ISO 8601.

## Exercise

An exercise is either a catalog exercise (seeded, shared, read-only) or a custom exercise created by one member, and it is of one kind, strength or cardio.

`{id, slug, name, kind, custom, archived, muscle_group, equipment, last_performed_at}`

- `slug`: the stable English slug of a catalog exercise, `null` for a custom exercise.
- `kind`: `"strength"` or `"cardio"`, chosen when a custom exercise is created and never changed. The catalog has about 60 strength exercises and six cardio exercises: `running` Correr, `walking` Caminar, `cycling` Bicicleta, `rowing` Remo, `elliptical` Elíptica and `swimming` Natación; their slugs are stable.
- `custom`: `true` for a custom exercise. `archived`: `true` only for an archived custom exercise; a catalog exercise is never archived.
- `muscle_group` and `equipment`: for a custom strength exercise the stored value or `null`; for a catalog exercise always `null` (the catalog keeps them without exposing them); for a cardio exercise, custom or catalog, always `null` because they do not apply.
- `last_performed_at`: `finished_at` of the member's newest non-deleted finished session that holds a completed set of the exercise (strength) or an entry with the exercise (cardio), or `null`.

Allowed `muscle_group` values: `back`, `biceps`, `calves`, `chest`, `core`, `glutes`, `hamstrings`, `quads`, `shoulders`, `traps`, `triceps`, `other`. Allowed `equipment` values: `barbell`, `bodyweight`, `cable`, `dumbbell`, `machine`, `other`.

## Name rules

- The stored name is the submitted name trimmed, with every run of whitespace collapsed to one space; it must have 1 to 80 characters after that.
- The comparison key of a name is the stored name decomposed (NFKD), stripped of combining marks, case-folded, so `Remo Pendlay`, ` remo  pendlay ` and `Rémo Pendlay` share a key.
- A name is a duplicate when its key equals the key of any catalog exercise or of any of the member's own exercises, archived ones included. Only equal keys are duplicates: there is no fuzzy matching, so `Press de banca` is accepted next to `Press banca`.
- Keys are compared per member: two members may each own an exercise with the same name. A duplicate excludes the exercise being edited itself.
- The stored model carries `id` as the only identity of an exercise and keeps the key apart from the name, so that import aliases (propose 11) can later map source names to an exercise without changing this contract. No alias is stored or exposed in this propose.

## Picker and library

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /exercises?q=&kind=` | `q` matches the name, case-insensitive and accent-sensitive as before; `kind` is `strength` (the default when absent) or `cardio` and selects the exercises of that kind only | `200 [{id, slug, name, kind, custom}]` with every catalog exercise of the kind and the member's own non-archived exercises of the kind that match, ordered by case-folded name and then id; muscle group and equipment are not exposed | `422 invalid_request` for another `kind` |
| `GET /exercises/library?q=&source=&archived=&kind=` | `source` is `all` (default) or `mine`; `archived=true` lists only the member's archived exercises, otherwise archived ones are left out; `kind` is `all` (default), `strength` or `cardio`; `q` as above | `200 {items: [exercise]}` ordered by case-folded name and then id; `source=mine` leaves out the catalog | `422 invalid_request` for another `source`, `archived` or `kind` value |

`GET /exercises/library` is declared before `GET /exercises/{id}`.

## Custom exercises

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /exercises` | `{name, kind?, muscle_group?, equipment?}`; `kind` absent (strength), `"strength"` or `"cardio"`; a cardio exercise takes no muscle group and no equipment | `201 exercise` with `custom: true`, `archived: false`, `slug: null` | `409 duplicate_name {existing: {id, name, custom, archived}}`; `422 invalid_exercise {fields: [{field, code}]}` |
| `GET /exercises/{id}` | none | `200 detail` for a catalog exercise or the member's own, archived ones included | `404` for an unknown exercise or another member's custom exercise |
| `PUT /exercises/{id}` | `{name, kind?, muscle_group?, equipment?}` replaces the editable fields; an omitted `muscle_group` or `equipment` becomes `null` | `200 exercise` with the same `id`; routines, drafts and sessions show the new name at the next read | `404`; `409 catalog_exercise`; `409 exercise_archived`; `409 duplicate_name`; `422 invalid_exercise` |
| `DELETE /exercises/{id}` | none | `200 {outcome, exercise}`: `outcome` is `"deleted"` with `exercise: null` when no stored row references the exercise, or `"archived"` with the archived `exercise` otherwise; repeating it on an archived exercise answers `200` with `"archived"` | `404`; `409 catalog_exercise` |
| `POST /exercises/{id}/restore` | none | `200 exercise` with `archived: false`; repeating it is not an error | `404`; `409 catalog_exercise` |

- `invalid_exercise` lists each offending field with a `code`: `required` (name empty after trimming), `too_long` (name above 80 characters), `invalid_value` (a `muscle_group`, `equipment` or `kind` outside the allowed values; `kind` other than `"strength"` or `"cardio"`) or `not_applicable` (a `muscle_group` or `equipment` sent for a cardio exercise). `kind` in a `PUT` must equal the stored kind, otherwise `422 invalid_exercise` with `invalid_value` on `kind`.
- A custom exercise is referenced, and so archived instead of deleted, when any routine item (of an active, archived or deleted routine, strength or cardio) or any session exercise or cardio entry (of a draft, a finished session or a deleted session) points to it. An exercise nothing points to is deleted for good and its name is free again; an archived exercise keeps its name reserved until it is restored or renamed.
- Renaming applies to every place that shows the exercise (routines, drafts, session detail, History, cardio entries, records, progression) because they all read the same exercise; sets, records and progression stay attached to it.
- Archived exercises are left out of `GET /exercises` and of the default library; the rules for routines and drafts are in `routines-api` and `session-api`.

## Detail

`GET /exercises/{id}` answers `{id, slug, name, kind, custom, archived, muscle_group, equipment, last_performed_at, used, routines, summary}`:

- `used`: `true` when any row references the exercise as described above.
- `routines`: number of the member's non-deleted routines, active or archived, that list the exercise at least once.
- For a strength exercise `summary` is `{sessions, sets, last, best}` over the member's non-deleted finished sessions only:
  - `sessions`: sessions with at least one completed set of the exercise; `sets`: completed sets of the exercise in them.
  - `last`: `{performed_at, sets: [{weight_kg, reps}]}` from the newest such session, as `GET /exercises/{id}/last-time` returns it, or `null`.
  - `best`: `{weight_kg, reps, date, session_id}` of the heaviest completed set with a load above zero; a tie goes to more reps and then to the earlier date, as the records of `progress-api`; or `null`.
  - With no such session `sessions` and `sets` are `0` and `last` and `best` are `null`: a missing figure is never zero.
- For a cardio exercise `summary` is `{sessions, duration_s, distance_km, last}` over the member's non-deleted finished cardio sessions only: `sessions` counts the sessions with an entry of the exercise; `duration_s` and `distance_km` are the sum of its entries' durations and distances (`distance_km` `null` when no entry has one, as the history contract); `last` is `{performed_at, duration_s, distance_km}` of the newest entry or `null`. With no such session `sessions` is `0` and the others are `null`: a missing figure is never zero. There is no best set, record or progression for cardio.
- Drafts and pending sets never count.
- `used` and `routines` count cardio routine items and cardio entries as they count strength ones.

## Visibility, export and deletion

- A custom exercise is visible and editable only by its owner: every other member gets `404` on the routes above and `422 unknown_exercise` when the id is sent in a routine or a draft. It is never shared through a professional template without an explicit snapshot (propose 13).
- Custom exercises, cardio ones included, belong to the member's data: the export of propose 14 must include them and deleting the member deletes them. This propose writes no audit entry; the audit trail belongs to propose 15 and the model does not block it.
