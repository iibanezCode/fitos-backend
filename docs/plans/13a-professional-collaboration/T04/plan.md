# Accreditation of invitation and demo seed verification

The integrated T03 implements both cases. The proposal incorrectly named tests.test_pro for the existing demo seed test; the corrected point names tests.test_dem. This task addresses T03 without changing behavior or persisted data. The professional contract findings remain deferred as recorded in the proposal review.

## Phase accredit

Inspect app/mail.py, app/seed_demo.py, tests/test_pro.py and tests/test_dem.py at the pinned base. Confirm that PRO-041 is covered by test_the_invitation_email_carries_names_and_a_link_only and PRO-042 by test_the_demo_seed_links_a_demo_trainer, including the second seed run and the granted scopes. Run both linked tests through the configured backend suite and record the results. Extend the linked PRO-041 test to create an invitation through the HTTP route with SmtpMailer connected to an ephemeral local SMTP catcher, seed a distinct nutrition value, and assert one delivered message excludes it as well as scopes and other health data. Retain the existing refusal and mail-failure checks. This changes test code only, with no production or persisted-data change.
