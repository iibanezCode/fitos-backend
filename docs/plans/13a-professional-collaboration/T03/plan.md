# T03 fitos-backend: demo seed and invitation email

## Audit and base

Plan for T03 of `13a-professional-collaboration` in `fitos-backend`, on `develop` after T01 (b6440ee) and T02 (ec7270d). Cases PRO-041 and PRO-042 (requirement PRO-R11) and contract `professional-api` (no change). Code read: `app/mail.py`, `app/pro/{service,collaboration,rules}.py`, `app/seed_demo.py`, `app/config.py`, `app/community/reports.py` (existing mail failure handling), `tests/test_dem.py`, `tests/test_pro.py`, `tests/conftest.py`.

Out of scope: the web invitation page (it already serves `/invitacion/{token}`), the flag in compose, any schema change. No migration and no persisted-data change: the seed only inserts rows into existing tables.

## Local decisions (not fixed by the proposal, contract or cases)

1. The email goes through the existing `Mailer` protocol: a new `send_invitation(recipient, member_name, token, expires_at)` on `SmtpMailer` (same host, port and timeout as the report mail, so it lands in the local catcher) and on the test `Outbox` (`invitations` list). One shared `invitation_text` builds the body from the member display name, `{settings.public_url}/invitacion/{token}` (the same setting the verify and reset emails use) and the expiry date as `dd/mm/yyyy`. The text receives no scope, measure or session value by construction; the test also checks it.
2. `POST /api/collaboration/invitations` sends the email after the invitation is stored and committed. A failed send never undoes or fails the invitation (same rule as the operator report mail): `service.send_invitation` swallows the error and returns False. Refused invitations (409, 422) send nothing. The member without a display name is named «Sin nombre», the existing constant.
3. The seed adds, only while `settings.professional_enabled` is true, `entrenador@demo.fitos.local` (account type professional, specialty trainer, name «Coach Demo», the demo password), an accepted invitation plus an active relation to the demo member with grants `training` and `progress`, and one pending invitation to `invitado@demo.fitos.local` with scope `nutrition`, plus the matching audit events (`invitation_accepted`, `invitation_created`). All accounts use `demo.fitos.local`, and invitations and relations hang from the demo member or the trainer, so `--reset` already removes them (the reset deletes by both member and professional id).
4. Idempotency is per piece: the trainer, the relation and the pending invitation are each created only if missing, also when the demo member already exists (so switching the flag on later completes an existing seed without touching its data). `seed()` still returns whether the demo member was created. A new pending invitation appends its email arguments to an `outbox` list; `main` sends them after the commit through `app.mail.get_mailer()`, and a failed send prints a warning to stderr without failing the seed. A second run sends nothing.
5. With the flag off the seed adds no trainer, relation, grant, invitation or audit row and sends nothing.

## Impact and regression

Changes: `app/mail.py` (protocol, SMTP mailer, Outbox, `invitation_text`), `app/pro/collaboration.py` (mailer dependency), `app/pro/service.py` (`send_invitation`), `app/seed_demo.py`, `tests/test_pro.py` and `tests/test_dem.py`. Existing invitation tests already use the `outbox` fixture, so they never reach a real SMTP server. The full default suite must pass; `tests/test_dem.py` already checks that reset covers every member-owned table.

## Phase invitation_email

PRO-041 `test_the_invitation_email_carries_names_and_a_link_only` (tests.test_pro): the member Ana, with a measurement and a session in the database, invites an address with training and nutrition: the outbox holds one email to that address naming Ana, holding `{public_url}/invitacion/tok-1` and the expiry date 08/01/2026, and none of the scopes, the weight, the waist, the routine name or the member email; the SMTP mailer (a captured `smtplib.SMTP`) sends the same text to the same address; a duplicate (409) and an invalid address (422) send nothing; and when the mailer raises, the invitation still answers 201 and is stored.

## Phase demo_seed

PRO-042 `test_the_demo_seed_links_a_demo_trainer` (tests.test_dem): flag on and the seed run twice: the second run leaves the whole database identical (dump equality), exactly one trainer in `demo.fitos.local`, one active relation granted training and progress, exactly one pending invitation whose token hash matches the link in the single email, an email naming the demo member with the public link and no scope or health value; then `--reset` replaces the demo member, trainer, relation and invitations without leftovers (the other demo accounts and rows are gone). Alongside, `test_the_demo_seed_adds_no_professional_data_while_the_flag_is_off` (not a linked case, runs in the suite) proves the flag-off behavior and that turning the flag on later only adds the professional rows.
