# T11 fitos-backend: accredit identity, settings and weekly progress

## Audit

Proposal review `a4fdffebbfe66e3476eec417e2fabe6f489a0f26` added T11 to address T02, T03, T08, T09 and T10 after correcting backend JUnit identities in the agreement. The pinned integration base is `8b8e9ffffaf64b68f518cc51d44b19e5b8c8937d`, with T10 incorporated at `2226ffeed2c7bb99aa83eb9f0c70361482101072`. The 31 assigned cases cover identity (AUT), account settings (ACC) and weekly progress (HIS). The agreement now points to existing test functions in seven backend modules; all those names were checked against the source at the base.

The existing backend behavior and tests are the subject of this adaptation. No app, API, contract, schema, persisted data, or test behavior change is planned. The DSDD local suite and its JUnit report will provide evidence at the T11 tested commit. If a link is missing, extra, or fails, record a T11 finding and route shared scope changes through proposal review.

## Decisions

1. Use the corrected backend test link from each relevant agreement point as the T11 verification part. For contract points ACC-001, ACC-010, AUT-001, AUT-007 and HIS-005, T11 accredits only the backend producer test; existing web links and manual validation remain with their own tasks and delivery.
2. Review dependencies follow the existing test-helper imports: settings depends on identity (`setup_member` and `login` from `tests/test_auth_session.py`), and progress depends on identity and settings (`login` and `profile`). Identity has no phase dependency. The listed paths identify the source modules to assess; no edits are expected.
3. Execute the full declared backend suite `python -m pytest --junitxml=artifacts/backend-tests.xml` at the candidate commit. The phase tests are the existing module groups; the 31 exact JUnit links bind individual task contributions.

## Impact and regression

The intended implementation adds only the T11 plan and DSDD task records in the task worktree. The existing 153-test backend suite is the regression check. Review the suite report for the exact JUnit `classname` and `name` pairs; a passing aggregate count alone is insufficient.

## Persisted data

All phases have `changes_data: false`. They read and execute existing tests; no migration, model, schema, or stored-data transformation is planned.

## Phase identity-accreditation

Accredit AUT-001 through AUT-015 using the corrected JUnit identities already implemented in the backend.

Source paths: `tests/test_auth_register.py`, `tests/test_auth_verify.py`, `tests/test_auth_session.py`, `tests/test_auth_reset.py`.

Run the listed modules as part of the full backend suite, inspect their JUnit identities, and compare the results with the corrected agreement links. No source edit is expected.

## Phase settings-accreditation

Accredit ACC-001, ACC-002, ACC-004 through ACC-006 and ACC-009 through ACC-012 using the corrected JUnit identities.

Source paths: `tests/test_acc_profile.py`, `tests/test_acc_security.py`.

Run the listed modules as part of the full backend suite, inspect their JUnit identities, and compare the results with the corrected agreement links. No source edit is expected.

## Phase progress-accreditation

Accredit HIS-005 through HIS-011 using the corrected JUnit identities.

Source paths: `tests/test_progress.py`.

Run the listed modules as part of the full backend suite, inspect their JUnit identities, and compare the results with the corrected agreement links. No source edit is expected.

## Verification parts

- **AUT-001** (contract): `tests.test_auth_register.test_aut_001_new_email_gets_check_email_and_one_mail`. Expected: The response is 202 check_email, one single-use verification email reaches Mailpit and the web shows check-your-email.
- **AUT-002** (backend): `tests.test_auth_register.test_aut_002_existing_email_gets_identical_response`. Expected: The response is identical to a new registration, no second account is created and the existing owner is not revealed.
- **AUT-003** (backend): `tests.test_auth_register.test_aut_003_short_password_is_rejected`. Expected: The response is 422 password_too_short, no account is created and the form shows the error.
- **AUT-004** (backend): `tests.test_auth_verify.test_aut_004_valid_link_verifies_the_account`. Expected: The response is 200 verified and the member can sign in.
- **AUT-005** (backend): `tests.test_auth_verify.test_aut_005_expired_or_used_link_is_410`. Expected: The response is 410 token_expired_or_used and the web offers to resend the link.
- **AUT-006** (backend): `tests.test_auth_verify.test_aut_006_resend_is_limited_by_cooldown`. Expected: The response is 429 resend_cooldown with retry_after_s.
- **AUT-007** (contract): `tests.test_auth_session.test_aut_007_verified_member_signs_in_with_httponly_samesite_lax_cookie`. Expected: The response is 200 with the member and the session cookie is HttpOnly and SameSite=Lax.
- **AUT-008** (backend): `tests.test_auth_session.test_aut_008_wrong_credentials_are_generic`. Expected: Both answer 401 invalid_credentials with the same body.
- **AUT-009** (backend): `tests.test_auth_session.test_aut_009_unverified_account_gets_403_and_no_session`. Expected: The response is 403 email_unverified and no session is created.
- **AUT-010** (backend): `tests.test_auth_session.test_aut_010_sixth_attempt_in_a_minute_is_limited`. Expected: The response is 429 rate_limited.
- **AUT-011** (backend): `tests.test_auth_session.test_aut_011_sign_out_ends_the_session`. Expected: The response is 204, the cookie is cleared and GET /api/auth/me then answers 401.
- **AUT-012** (backend): `tests.test_auth_session.test_aut_012_authenticated_route_needs_a_session`. Expected: The response is 401.
- **AUT-013** (backend): `tests.test_auth_reset.test_aut_013_forgot_password_answers_the_same`. Expected: Both answer 202 with the same body.
- **AUT-014** (backend): `tests.test_auth_reset.test_aut_014_reset_sets_password_and_revokes_every_session`. Expected: The response is 200, the new password works and both earlier sessions answer 401.
- **AUT-015** (backend): `tests.test_auth_reset.test_aut_015_used_reset_link_is_rejected`. Expected: The response is 410 token_expired_or_used.
- **ACC-001** (contract): `tests.test_acc_profile.test_acc_001_saving_the_display_name_completes_onboarding`. Expected: GET /api/auth/me reports onboarded true and the web opens Hoy.
- **ACC-002** (backend): `tests.test_acc_profile.test_acc_002_blank_display_name_is_rejected`. Expected: The response is 422 and the member stays in onboarding.
- **ACC-004** (backend): `tests.test_acc_profile.test_acc_004_new_profiles_get_defaults`. Expected: Units are kg, locale is es-ES and theme is light.
- **ACC-005** (backend): `tests.test_acc_profile.test_acc_005_member_updates_profile`. Expected: The response is 200 and the profile returns the new values.
- **ACC-006** (backend): `tests.test_acc_profile.test_acc_006_unknown_timezone_is_rejected`. Expected: The response is 422 and the profile is unchanged.
- **ACC-009** (backend): `tests.test_acc_profile.test_acc_009_theme_choice_is_kept`. Expected: The response is 200, the profile returns dark and the web applies it on the next visit.
- **ACC-010** (contract): `tests.test_acc_security.test_acc_010_password_change_keeps_current_session_and_revokes_others`. Expected: The response is 204, the first session still works and the second answers 401.
- **ACC-011** (backend): `tests.test_acc_security.test_acc_011_wrong_current_password_is_refused`. Expected: The response is 403 wrong_current_password and nothing changes.
- **ACC-012** (backend): `tests.test_acc_security.test_acc_012_member_ends_another_session`. Expected: The response is 204, the list marks the current one and the ended one answers 401.
- **HIS-005** (contract): `tests.test_progress.test_the_week_counts_only_this_weeks_sessions`. Expected: Only this week's sessions and volume are returned, with no target and no streak.
- **HIS-006** (backend): `tests.test_progress.test_volume_sums_load_times_reps_of_completed_sets`. Expected: The session adds 500 kg of volume.
- **HIS-007** (backend): `tests.test_progress.test_sunday_2330_in_madrid_stays_in_that_week`. Expected: The session counts in that week and not in the next.
- **HIS-008** (backend): `tests.test_progress.test_a_timezone_change_recalculates_the_week`. Expected: The session now counts in the following week.
- **HIS-009** (backend): `tests.test_progress.test_deleting_a_session_updates_both_weekly_figures`. Expected: The weekly progress and today's sessions no longer include it.
- **HIS-010** (backend): `tests.test_progress.test_an_empty_week_shows_zeros`. Expected: Sessions and volume are 0.
- **HIS-011** (backend): `tests.test_progress.test_today_s_sessions_follow_the_local_day`. Expected: Only those started on the member's current local day are listed.
