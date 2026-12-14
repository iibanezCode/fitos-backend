# Professional API contract (propose 13a)

Routes under `/api`. Errors use the shared body `{error: {code, ...}}`. Every route answers `404 not_found` with the same body while `FITOS_PROFESSIONAL_ENABLED` is not `true`. Without a session a route answers `401 unauthenticated`, except the invitation lookup and the professional signup, which are addressed by the invitation token. Member routes answer `403 not_a_member` to a professional session and professional routes answer `403 not_a_professional` to a member session. Timestamps are ISO 8601 UTC.

A professional reads only through the current relation and grants, evaluated on every request. A client with no active relation, an unknown member and a member id that does not exist answer the same `404 not_found`; a client with an active relation but no grant for the requested scope answers `403 scope_not_granted`. Nothing returned to a professional ever holds recipes, private notes, the community handle or profile, the client email, or any scope that was not granted.

## Scopes and statuses

- Scopes: `training`, `nutrition`, `progress`. An invitation and a relation hold at least one.
- Invitation `status`: `pending`, `accepted`, `declined`, `revoked`, `expired`. A pending invitation expires 7 days after creation (`expires_at`); once past it every read reports `expired` and every action answers `410 invitation_unavailable`.
- Relation `status`: `active`, `ended`, with `ended_by` in `member`, `professional`. An ended relation is never reopened; a new invitation creates a new relation.
- Specialty: `trainer`, `nutritionist`.

## Member routes

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /collaboration/invitations` | `{email, scopes}` | `201 invitation` `{id, email, scopes, status, expires_at, created_at}`; an email is sent to the invited address | `422 invalid_invitation {field}` for an empty or unknown scope, an invalid email or the member's own email; `409 invitation_pending`; `409 relation_active` |
| `GET /collaboration/invitations` | none | `200 {items: [invitation]}` newest first | none |
| `POST /collaboration/invitations/{id}/revoke` | none | `200 invitation` with status `revoked` | `404 not_found`; `410 invitation_unavailable` |
| `GET /collaboration/relations` | none | `200 {items: [relation]}` with `relation` `{id, professional: {name, specialty}, scopes, status, started_at, ended_at, ended_by}` | none |
| `PUT /collaboration/relations/{id}/scopes` | `{scopes}` | `200 relation` | `422 invalid_scopes`; `409 relation_ended`; `404 not_found` |
| `POST /collaboration/relations/{id}/revoke` | none | `200 relation` with status `ended`, `ended_by` `member`; the next professional request is denied | `409 relation_ended`; `404 not_found` |
| `GET /collaboration/audit?cursor=` | none | `200 {items: [event], next}` newest first, only the member's own events | none |

`event` is `{id, at, kind, professional: {name}, scope}` with `kind` in `invitation_created`, `invitation_accepted`, `invitation_declined`, `invitation_revoked`, `invitation_expired`, `grants_changed`, `relation_ended`, `account_linked` and `read`; `scope` is set for `read` and `grants_changed` and is otherwise `null`. An event never holds a health value.

## Invitation link and professional account

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /pro/invitations/by-token/{token}` | none | `200 {status, member_name, scopes, expires_at, invited_email, account_exists}` | `404 not_found` for an unknown token |
| `POST /pro/signup` | `{token, name, password, specialty}` | `201` professional session; the account email is the invited email, verified by the link | `404 not_found` without a token, with an unknown or revoked token or when an account already exists; `410 invitation_unavailable` when expired; `422 invalid_specialty`; `422 invalid_request` |
| `POST /pro/invitations/{id}/accept` | `{link_account?}` | `200 relation` active with one grant per invited scope | `403 not_a_professional`; `409 email_mismatch` when the account email differs and `link_account` is not `true` (when true the event `account_linked` is audited); `409 client_limit` when the professional already has 20 active clients, leaving the invitation pending; `410 invitation_unavailable` |
| `POST /pro/invitations/{id}/decline` | none | `200 invitation` with status `declined` | `410 invitation_unavailable`; `404 not_found` |
| `GET /pro/invitations` | none | `200 {items: [invitation]}` addressed to the professional email, with `member_name` and no member email | none |

## Professional routes

All are read-only; there is no write route for a client's data.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `GET /pro/clients?status=active\|ended&q=` | none | `200 {items: [client], active_count, limit: 20}` with `client` `{id, name, scopes, status, started_at, ended_at}`; `q` filters by name | `422 invalid_request` |
| `GET /pro/clients/{id}/summary` | none | `200 {client, scopes, training?, nutrition?, progress?}`; each key appears only when granted: `training` `{last_session_at, sessions_last_30_days}`, `nutrition` `{target, days_logged_last_7}`, `progress` `{latest_weight, latest_waist, streak_weeks}` | `404 not_found`; `403 scope_not_granted` is never used here |
| `GET /pro/clients/{id}/training` | none | `200 {sessions: [strength and cardio], routines, weekly_volume}` | `404 not_found`; `403 scope_not_granted` |
| `GET /pro/clients/{id}/nutrition` | none | `200 {days: [{date, calories, protein, carbs, fat}], target}` | `404 not_found`; `403 scope_not_granted` |
| `GET /pro/clients/{id}/progress` | none | `200 {weight_trend, waist_trend, records, streak_weeks}` | `404 not_found`; `403 scope_not_granted` |
| `GET /pro/me` | none | `200 {name, email, specialty}` | none |
| `PATCH /pro/me` | `{name}` | `200` the same body; the specialty cannot be changed | `422 invalid_request` |

Each successful read of `training`, `nutrition` or `progress` writes the audit event `read` with that scope. The summary writes none. Other methods on the client routes answer `404` or `405`.
