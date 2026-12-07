# Profile API contract (propose 01)

Authenticated routes under `/api/me`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `PUT /profile` | `{display_name, timezone (IANA), units: "kg" \| "lb"}` | `200 {profile}` | `422` blank name or unknown zone |
| `GET /profile` | none | `200 {display_name, timezone, units, locale: "es-ES", theme}` | `401` |
| `PUT /preferences` | `{theme: "light" \| "dark"}` | `200` | `422` |
| `POST /password` | `{current_password, new_password}` | `204`; current session kept, others revoked | `403 wrong_current_password`; `422` |
| `GET /sessions` | none | `200 [{id, device, created_at, current}]` | `401` |
| `DELETE /sessions/{id}` | none | `204` | `404` |

Onboarding finishes when `display_name` is first saved. Weight values stay in kg in every other contract; `units` is presentation only.
