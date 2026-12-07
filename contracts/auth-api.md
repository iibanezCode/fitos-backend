# Auth API contract (propose 01)

All routes live under `/api/auth`, JSON, errors as `{"error": {"code": string}}`. The session is an `HttpOnly`, `SameSite=Lax` cookie.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /register` | `{email, password}` (password ≥ 12 chars, no composition rules) | `202 {status: "check_email"}`, identical for new and existing emails | `422 password_too_short` |
| `POST /verify` | `{token}` | `200 {status: "verified"}` | `410 token_expired_or_used` |
| `POST /verify/resend` | `{email}` | `202`, identical for any email | `429 resend_cooldown {retry_after_s}` |
| `POST /login` | `{email, password}` | `200 {member}` + cookie | `401 invalid_credentials` (generic); `403 email_unverified`; `429 rate_limited` after 5 attempts per minute per IP and email |
| `POST /logout` | none | `204`, cookie cleared | none |
| `POST /password/forgot` | `{email}` | `202`, identical for any email | none |
| `POST /password/reset` | `{token, password}` | `200`, all member sessions revoked | `410 token_expired_or_used`; `422 password_too_short` |
| `GET /me` | none | `200 {id, email, display_name \| null, onboarded}` | `401` |

Tokens are single-use, hashed at rest and short-lived. Any authenticated route answers `401` without a valid session.
