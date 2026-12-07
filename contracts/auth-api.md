# Auth API contract (propose 01)

All routes live under `/api/auth`, JSON, errors as `{"error": {"code": string}}`. The session is an `HttpOnly`, `SameSite=Lax` cookie. Every POST requires an allowed `Origin`, or an allowed `Referer` origin if `Origin` is absent; otherwise it returns `403 csrf_failed`. When logging out with a valid session, the `X-CSRF-Token` header must match the JS-readable `fitos_csrf` cookie; otherwise it returns `403 csrf_failed`.

| Route | Request | Success | Failure |
| --- | --- | --- | --- |
| `POST /register` | `{email, password}` (password ≥ 12 chars, no composition rules) | `202 {status: "check_email"}`, identical for new and existing emails | `422 password_too_short` |
| `POST /verify` | `{token}` | `200 {status: "verified"}` | `410 token_expired_or_used` |
| `POST /verify/resend` | `{email}` | `202`, identical for any email | `429 resend_cooldown {retry_after_s}` |
| `POST /login` | `{email, password}` | `200 {member}` + cookie | `401 invalid_credentials` (generic); `403 email_unverified`; `429 rate_limited` after 5 attempts per minute per IP and email |
| `POST /logout` | CSRF header when a valid session exists | `204`, cookie cleared | `403 csrf_failed` |
| `POST /password/forgot` | `{email}` | `202`, identical for any email | none |
| `POST /password/reset` | `{token, password}` | `200`, all member sessions revoked | `410 token_expired_or_used`; `422 password_too_short` |
| `GET /me` | none | `200 {id, email, display_name \| null, onboarded}` | `401` |

Tokens are single-use, hashed at rest and short-lived. Any authenticated route answers `401` without a valid session.

Verification and password-reset emails link to `/verify-email?token=...` and `/reset-password?token=...`, respectively. Malformed request bodies return `422 invalid_request`.
