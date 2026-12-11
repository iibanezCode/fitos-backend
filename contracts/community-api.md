# Community API contract (propose 14)

Routes under `/api`. Errors use the shared body `{error: {code, ...}}`. Every route answers `401 unauthenticated` without a session, except `GET /community/profiles/{handle}`, which accepts an optional session. Another member's data is never returned except through the projection below, and a handle that does not exist, that is not visible to the viewer or that is blocked in either direction answers the same `404 {error: {code: "not_found"}}`, with the same body and no extra detail, in the profile lookup, the friend requests and the other routes that act on a handle. The one exception is `POST /community/reports`: filing a report is still allowed (`201`) when a block exists in either direction between the reporter and the reported member, and only an unknown handle answers `404 not_found` there. Timestamps are ISO 8601 UTC; dates are local dates in the member's timezone.

## Handles

A handle is stored normalized: the server lowercases the input, then validates it.

- Length from 3 to 30 characters, otherwise `length`.
- Characters `a-z`, `0-9`, `_` and `-` only and a letter first, otherwise `format`.
- Not a reserved name, otherwise `reserved`. Reserved: `admin`, `administrator`, `root`, `support`, `help`, `fitos`, `api`, `app`, `u`, `me`, `www`, `mail`, `null`, `undefined`, `system`, `staff`, `moderator`, `security`, `privacy`, `terms`, `about`, `login`, `logout`, `register`, `settings`, `status`, `hoy`, `entreno`, `progreso`, `nutricion`, `asistente`, `comunidad`, `community`, `ajustes`, `notificaciones`, `importar`.
- Unique case-insensitively, otherwise `409 handle_taken`.
- The first handle can be set at any time. After that a member can change it at most once every 30 days, counted from the last change (the first set does not count as a change): `429 handle_change_too_soon {available_from}` with the UTC instant at which the change becomes possible.
- A released handle is free for anyone at once and the old link answers `404 not_found`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `PUT /community/handle` | `{handle}` | `200 profile` (own profile below); setting the handle the member already has is `200` and changes nothing | `409 handle_taken`; `422 invalid_handle` whose error body is `{error:{code:"invalid_handle", reason}}` with `reason` in `length`, `format` or `reserved`; `429 handle_change_too_soon {available_from}`; `429 rate_limited` |

## Own profile and visibility

Visibility is a value in `private`, `friends` or `public` for each of four fields: `display_name`, `bio`, `streak` and `weekly_sessions`. Every field is `private` until the member changes it. The handle is identity, not a field: it is shown to a viewer who can see at least one field and in the member's own friend rows. The initials avatar is generated from the display name and is shown with it.

- `display_name` is the account display name (ACC); it is edited in Ajustes, not here. `initials` is the first letter of each of the first two words of the display name, uppercased (`María José Pérez` gives `MJ`, `Ana` gives `A`); when the member has no display name it is the first letter of the handle, uppercased; there is no photo.
- `bio` is optional text of at most 160 characters after trimming; an empty bio is stored as `null`.
- `public` can be saved only while the configuration flag `FITOS_PUBLIC_PROFILE_ENABLED` is `true`. The flag is `false` unless set, and the legal checklist in `docs/release-readiness.md` must be met before it is turned on. While the flag is off a stored `public` behaves as `friends`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /community/profile` | none | `200 profile` | none |
| `PUT /community/profile` | `{bio?, visibility?}` where `visibility` holds any of the four keys; omitted keys keep their value | `200 profile` | `422 invalid_profile {fields: [{field, code}]}` with code `too_long` for `bio` or `invalid_value` for a visibility value; `422 public_profile_disabled` when a value is `public` and the flag is off |
| `GET /community/profile/preview?as=friend\|public` | none | `200 {as, visible, profile}`: `profile` is exactly the projection that a friend or an anonymous visitor receives from `GET /community/profiles/{handle}`, without `relation`, and `null` with `visible: false` when that viewer would see nothing | `422 invalid_request` for another `as` |

`profile` (own) is `{handle, display_name, initials, bio, visibility: {display_name, bio, streak, weekly_sessions}, handle_changed_at, handle_available_from, public_profile_enabled}`. `handle` is `null` until it is set. `handle_available_from` is `null` when a change is allowed now. The profile row is created on the first write; reading never creates it. A change to any visibility value writes the audit event `visibility_changed`.

## Viewing a profile (projection and allowlist)

`GET /community/profiles/{handle}` accepts the optional session. The server resolves the viewer as `self`, `friend` (an accepted friendship) or `none` (any other signed-in member or an anonymous visitor), and returns only what that viewer may see:

| Field value | `self` | `friend` | `none` |
| --- | --- | --- | --- |
| `private` | shown | hidden | hidden |
| `friends` | shown | shown | hidden |
| `public` (flag on) | shown | shown | shown |

When the flag is off, anonymous visitors and signed-in non-friends always get `404 not_found`, and a stored `public` is treated as `friends`.

`200 {handle, relation, display_name?, initials?, bio?, streak_weeks?, sessions_this_week?}`:

- A hidden field is absent from the body, not `null` and not `0`. `initials` appears with `display_name`.
- `streak_weeks` is `streak.current_weeks` of `GET /progress/training` for the owner, as of now. `sessions_this_week` is the number of completed, non-deleted sessions of the owner in the current Monday-to-Sunday week in the owner's timezone. A real zero is `0`.
- Nothing else is ever returned: no weight, waist, measurement, calories, macros, meals, routines, imports, professional data, assistant content or session list, and no target.
- If the viewer is not `self` and every field is hidden, the answer is `404 not_found`, indistinguishable from an unknown handle. A blocked member, in either direction, also gets `404 not_found`.
- A viewer's relation and visibility are re-checked on every request. The response carries `Cache-Control: private, no-store` and `X-Robots-Tag: noindex, nofollow`.
- At most 60 requests per minute per client IP across `GET /community/profiles/{handle}`, `PUT /community/handle` and `POST /community/friend-requests`; the next answers `429 rate_limited {retry_after_s}`.

## Friend requests and friendships

A friendship exists only when the recipient accepts a request. There are no followers, no search, no directory and no suggestions: a member is added only by sending a request to an exact handle. A member needs their own handle to send a request.

A request is `{id, status: "pending", created_at}` with its counterpart `{handle}`; a counterpart only shows a handle, never a display name, until the friendship exists. The sender is never told that a request was declined, and the recipient is never told that one was cancelled.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /community/friend-requests` | `{handle}` of the recipient | `201 {id, status, to: {handle}, created_at}` | `404 not_found` for an unknown handle or a blocked pair in either direction where the sender is the blocked one; `409 handle_required` when the sender has no handle; `409 blocked` when the sender blocked that member; `409 request_exists {id}`; `409 request_incoming {id}` when the recipient already asked the sender; `409 already_friends`; `409 friend_limit` when either side has 100 friends; `422 self_request`; `429 rate_limited {scope, retry_after_s}` with `scope` in `daily` or `target` |
| `GET /community/friend-requests` | none | `200 {incoming: [{id, from: {handle}, created_at}], outgoing: [{id, to: {handle}, created_at}]}` newest first | none |
| `POST /community/friend-requests/{id}/accept` | none, by the recipient | `200 {handle, since}` of the new friend | `404` for an unknown request or one that is not the member's to accept; `409 not_pending`; `409 friend_limit` |
| `POST /community/friend-requests/{id}/decline` | none, by the recipient | `204` | `404`; `409 not_pending` |
| `DELETE /community/friend-requests/{id}` | none, by the sender | `204` cancels the request | `404`; `409 not_pending` |
| `GET /community/friends` | none | `200 {items: [{handle, since, profile}]}` ordered by `handle` ascending, never ranked; `profile` is the `friend` projection without `handle` and `relation` (`{}` when the friend shares nothing) | none |
| `DELETE /community/friends/{handle}` | none | `204`, immediate for both members | `404` when the handle is not a friend |

Limits, counted on request creation and over a rolling window: 10 requests per member per 24 hours (`daily`) and 3 requests to the same target per 30 days (`target`), counting requests that were declined or cancelled. A cancelled or declined request can be sent again while those limits allow. Declining, cancelling and removing a friend create no notification.

## Blocks

A block is created by one member and applies in both directions at once. Creating it removes the friendship and every pending request between the two, deletes the social notifications that refer to the pair, hides both profiles from each other and prevents requests. The blocked member is not notified and sees only the same `not_found`. Removing a block does not restore the friendship.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /community/blocks` | none | `200 {items: [{handle, created_at}]}` ordered by `created_at` descending | none |
| `PUT /community/blocks/{handle}` | none | `204`; idempotent | `404 not_found` for an unknown handle; `422 self_block` |
| `DELETE /community/blocks/{handle}` | none | `204` | `404` when the member has no block on that handle |

A block writes the audit events `block_created` and `block_removed`.

## Reports

A report is filed against a handle. Triage is out of band by the operator; there is no admin route, role or console and no route that lists, reads or updates reports. The reporter receives only a generic confirmation and is never told the outcome. A report never changes visibility, a friendship or a block by itself. A block between reporter and reported, in either direction, does not prevent the report: it answers `201` as without the block.

`reason` is one of `harassment`, `impersonation`, `inappropriate_content`, `spam` or `other`. `note` is optional text of at most 500 characters after trimming.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /community/reports` | `{handle, reason, note?}` | `201 {id}` | `404 not_found` for an unknown handle only, never because of a block; `409 report_open {id}` when the reporter already has an open report against that member; `422 self_report`; `422 invalid_report {fields: [{field, code}]}` with code `invalid_value` for `reason` or `too_long` for `note`; `429 rate_limited {scope: "daily", retry_after_s}` |

- At most 5 reports per member per 24 hours (rolling) and one open report per reporter and reported member.
- The server stores `{id, reporter, reported, reported_handle, reason, note, snapshot, state, created_at, operator_emailed}`: `state` is `open`, `actioned` or `dismissed` and starts `open`; `snapshot` is the projection of the reported member that the reporter could see at that moment (the same body as `GET /community/profiles/{handle}`); `operator_emailed` records whether the operator email was sent.
- The report is stored first. The operator email, sent to `FITOS_OPERATOR_EMAIL` (default `operator@fitos.local`, captured by Mailpit locally) with the subject `[FitOS] Nuevo reporte {id}`, carries the report id, reason, note, both handles, the snapshot and the creation time. A failed send never fails the request: the report is kept and `operator_emailed` stays `false`.
- Every report writes the audit event `report_created`.
- A report older than 12 months is deleted entirely with its snapshot; the sweep runs when a report is created and through the purge function below.

## Notifications (in app only)

A notification is `{id, type, group, created_at, read, payload}`. This propose emits two types in the group `social`: `friend_request_received` with `payload {request_id, handle}` for the recipient and `friend_request_accepted` with `payload {handle}` for the sender. Other modules add their types later with their own groups. Social events never send email.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /notifications?limit=&cursor=` | `limit` from 1 to 50, default 20; `cursor` is the opaque `next_cursor` of the previous page | `200 {items: [notification], next_cursor, unread_count}` newest first, `next_cursor` is `null` on the last page | `422 invalid_request` |
| `GET /notifications/unread-count` | none | `200 {unread_count}` | none |
| `POST /notifications/read` | `{ids: [id]}` with 1 to 50 ids, or `{all: true}` | `200 {unread_count}`; already read ones stay read | `404` when any id is not the member's, with nothing changed; `422 invalid_request` when both or neither of `ids` and `all` are sent |

`unread_count` is the number of the member's notifications without `read` and never counts types separately. Notifications of a blocked pair are removed. There is no streak-pressure or marketing notification.

## Data removal (account deletion cascade)

The product has no account deletion yet; propose 15 adds it and MUST call the community purge. The backend provides `purge_member_community(member_id)`, which deletes in one transaction the member's profile and handle, friend requests (sent and received), friendships, blocks they made and blocks made against them, and notifications; it keeps reports (see below) and audit events; it leaves every other member's own data intact, and the member's friends lose them at once. Reports where the member is the reporter or the reported keep only `id`, `reason`, `state` and `created_at`: both member identifiers, `reported_handle`, `snapshot` and `note` are dropped, even though the other member stays. Audit events keep the event type, the timestamp and a random per-account pseudonym that cannot be traced to the account once the profile is deleted.

## Audit events

`visibility_changed`, `block_created`, `block_removed` and `report_created`, each with the event time and a random per-account pseudonym of the actor (and of the target when there is one), never a handle, an email or a note. The retention of the audit events (12 months) and the audit trail view are implemented by propose 15; the community sweep of propose 14 covers reports only.

## Export impact

The social graph (handle, bio, visibility, friends, pending requests, blocks) and the reports the member filed belong to the export of propose 15. Notifications are not exported.
