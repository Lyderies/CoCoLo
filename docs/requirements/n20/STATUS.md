# H-N20 / H-U21-B-1 (provider-independent part): owner VM sign-in entry wiring

Branch fix/111-n20 from af4adf031, builder b-n20. Brief: control project reviews/040-g2-build-plan/brief-n20.md (verifier
corrections win). Containers stay off: ACTIVATION_BLOCKERS and SETTINGS unchanged, version unchanged (0.8.110).

## What existed (af4adf031)
- login_store.py: TrustedIdentitySource (default observe() -> None, i.e. unobservable), VMLoginController.sign_in
  (reserves the selected writer, invalidates the old identity, calls commit_credentials, rechecks the writer, observes,
  binds through the lease-checked LoginStore.bind_identity), from D1325 Stage B (U21-B1/B2).
- container_launch.py:820-825 start_provider(login=True) refuses ("CoCoLo sign-in happens in the VM controller").
- No owner VM sign-in entry, no credential persistence contract, and NO production caller of VMLoginController.sign_in
  (only tests). No owner CLI or terminal command for sign-in exists.

## What this unit built (switched off)
- login_store.TrustedCredentialPersistence (login_store.py:1179): data-free persistence contract; default
  available=False, commit() never True.
- login_store.SIGN_IN_CONTAINMENT_MARKERS (login_store.py:1196) and _sign_in_contained(): child-session variable (any
  value) or a containment/engine marker present or unconfirmable (child_launch._marker_present) refuses.
- login_store.owner_vm_sign_in(state_root, provider, name, *, persistence=None, identity_source=None)
  (login_store.py:1205): refuses (nothing changed, no state created) from a child/container, for a bad provider/name,
  or while persistence is unavailable (the production default: SWITCHED OFF); otherwise calls the controller.
- PRODUCTION CALL SITE of VMLoginController.sign_in: login_store.py:1224
  `controller.sign_in(provider, name, commit_credentials=persistence.commit)`, the only one in the runtime
  (test_no_settings_or_container_route_reaches_the_entry pins that count). A failed reservation (LoginBusy from reserve: held, unsettled, awaiting reconciliation or an exclusive-create collision; the text names no holder)
  returns a plain refusal with nothing changed. The binder is not duplicated; the gated runner writer
  (container_launch.py:526-530) is not used; container_launch.py does not reference the entry or controller.
- The entry takes no settings or launcher argument; persistence/identity_source are the provider implementation slots.

## Requirements and evidence (tests/requirements/n20.json; codex tests.test_golive_u21_binding.OwnerSignInEntryTests)
Red at c3fc53d05 (8 of 8 failed: entry missing), green after the change:
- N20-1: test_entry_calls_the_controller_for_the_selected_writer_and_binds (both providers, binder called once),
  test_production_identity_source_is_unobservable_and_says_nothing_was_bound.
- N20-2: test_without_provider_persistence_the_entry_is_switched_off_and_changes_nothing.
- N20-3: test_re_sign_in_replaces_the_binding_only_through_the_entry,
  test_crash_after_persistence_leaves_the_login_unbound_and_resign_in_recovers,
  test_stale_completion_through_the_entry_neither_binds_nor_releases_the_successor.
- N20-4: test_entry_refuses_from_a_child_or_container_before_touching_state,
  test_entry_refuses_when_a_marker_absence_cannot_be_confirmed (fix r1),
  test_no_settings_or_container_route_reaches_the_entry.
- Fix round 1 additions: N20-2 test_truthy_non_true_availability_stays_switched_off,
  test_unreadable_availability_refuses_plainly_with_nothing_changed; N20-3
  test_store_or_reserve_failure_refuses_plainly_with_nothing_changed,
  test_writer_cleanup_failure_is_reported_plainly_and_leaves_the_login_usable,
  test_busy_login_refuses_with_the_store_files_unchanged.

## Tests run (tools/run-tests.sh, all green except the expected digest)
- codex: test_golive_u21_binding, test_golive_git_inventory, test_golive_activation, test_lifetime_cap_guard,
  test_golive_logins, test_golive_identity, test_golive_identity_markers, test_golive_u21_checklist,
  test_review_verdict_required: 137 tests OK, about 19 s.
- root: test_generate_test_metadata, tests.test_s1_launch_metadata: 9 tests OK, about 18 s.
- parallel_tests.py --module codex:tests.test_golive_u21_binding: metadata_errors [].
- codex test_runtime_release: the expected runtime-digest failure only (version is primary-owned). New runtime digest
  9c95bdb70c6dc98b45515f2b987f4c3fd17183d3e948d48ab5a7aa38f4c9c239 (0.8.110 recorded 7a07ebe2...).
- ruff check . clean. Catalogue regenerated twice, byte-identical, exit 0 both times.

## Provider facts still open (needed before any provider implementation; G3 bounded observation, D1325)
Per provider (Codex, Claude) and per platform (Mac VM, Lima Linux), all OPEN:
1. Trusted credential persistence: location class, ownership/permissions, update behaviour, keyring availability, and
   whether trusted persistence keeps exclusive access (fills TrustedCredentialPersistence.commit).
2. Trusted identity source: which account observation is available on the VM side, independent of child-writable state,
   stable across sign-in, and whether a selected-account change is detectable (fills TrustedIdentitySource.observe;
   result format is only a 64-lowercase-hex fingerprint, container_launch.py:408-410).
3. Sign-in flow type and callback requirements (device code, browser callback port, API key).
4. Where the owner runs the entry inside the VM (owner command/terminal step): not built; no owner CLI exists.
Owner-live proof still OPEN: successful sign-in and re-sign-in binding through this entry for both providers on Mac and
Linux (CL:72,104; GL-LIVE-2 / H-LIVE-02), separate from later GL-ID-1 settlement and recovery.

## Outgoing hand-offs
- H-N20-1: provider TrustedCredentialPersistence + TrustedIdentitySource implementations for codex and claude, passed
  into owner_vm_sign_in (login_store.py:1205); proof unit + owner-live + review; receiver: U21 after G3 facts
  (WORKER-BRIEFS order step 3).
- H-N20-2: an owner-facing command in the VM that calls owner_vm_sign_in (production caller of the entry); proof unit
  through that command + owner-live; receiver: U21 with H-N20-1.
- H-N20-3: owner-live identity-binding-both-providers through this entry (GL-LIVE-2); proof owner-live; receiver: owner
  GL-LIVE-2 at G3/G6.

## Fix round 1 (CoCoLo review 040-n20-review-run-20261216-231312)
Commits: 2a2dee938 (tests; red: the three F3 tests raised raw exceptions), bf84d6caa (code, pin, catalogue).
- F1: the marker test now runs every case in a fresh state folder with only its own evidence: the child-session variable
  ('1', 'other', empty), and each PRODUCTION marker (CHILD_CONTAINMENT_FILE, /run/.containerenv, /.dockerenv) alone, through
  a fake view of exactly those paths, after a control case that reaches the controller; plus each injected temp marker file
  alone, removed before the next case.
- F2: child_launch._marker_present already fails closed (only FileNotFoundError from lstat counts as absent; any other
  OSError is presence). No code change; the new test makes each production marker's lookup raise PermissionError and the
  entry refuses with no state created.
- F3: login_store.owner_vm_sign_in treats an exception reading persistence.available as unavailable, and turns any
  non-LoginBusy exception from LoginStore() or reserve() into a plain refusal (no sign-in started, nothing changed).
  VMLoginController.sign_in now runs its body in _sign_in_selected and catches a writer-cleanup exception: it returns its
  result plus "Its login writer could not be released cleanly; check this login's status before using it." (the lease
  closes its descriptor even then, so the login is not left locked). BaseException still propagates (crash test).
- F4: truthy non-True availability (1, 'yes', 1.0, [True], an object with __bool__ True) refuses; busy refusal leaves every
  store file and folder byte-identical.
- F5: the single-caller test walks the AST of every .py in the runtime codex_agents package (recursively) and requires
  exactly one sign_in(...) call, inside login_store.owner_vm_sign_in.
- F6: the crash test (test_crash_after_persistence_leaves_the_login_unbound_and_resign_in_recovers) simulates the
  interruption by a BaseException raised from commit only. Recovery after real process death (killed between credential
  persistence and binding, then a restart) is NOT proven here and stays an OPEN live item (owner-live with H-N20-3).
- Breakage proofs (temporary edits, reverted): dropping /.dockerenv from the check, ignoring an empty child variable,
  counting an unconfirmable marker absent, accepting truthy availability, writing a file on the busy refusal, and adding a
  sign_in call in login_store or child_launch each turned the matching new test red.
- Tests (tools/run-tests.sh): codex test_golive_u21_binding, test_golive_activation, test_lifetime_cap_guard,
  test_golive_logins, test_golive_identity, test_golive_identity_markers, test_golive_git_inventory,
  test_review_verdict_required, test_golive_u21_checklist: 143 OK, 20 s; root test_generate_test_metadata,
  tests.test_s1_launch_metadata: 9 OK, 18 s; parallel_tests --module codex:tests.test_golive_u21_binding metadata_errors [];
  catalogue regenerated twice byte-identical; ruff clean. codex test_runtime_release: expected digest failure only, new
  runtime digest 0f069664c28324e1f6db81e7aaf61d526be0463dd6ff37a2bc077e9b1a62a21a (version unchanged, primary-owned).

## Fix round 2 (CoCoLo review 040-n20-confirm-run-20261216-232440, G1-G3)
- G1: every open/reserve refusal now says exactly what is true. Store/reserve failure: "no sign-in started and no
  credential or binding was changed (an empty login folder or writer lock file may remain)". Busy (LoginBusy from
  reserve): "no sign-in started and no credential or binding was changed". The contained, bad-name and switched-off
  refusals keep "nothing was changed" (true: they return before any state is created; their tests check no state folder).
  New test test_fresh_store_reserve_failure_says_exactly_what_may_remain: on a FRESH store a lock-step failure leaves
  exactly logins/, logins/codex/, logins/codex/primary/, login-locks/ and an EMPTY codex-primary.lock; no credential, no
  binding, no writer marker; the login is reservable right away.
- G2 (no product change; the descriptor does not leak): test_true_writer_finish_failure_closes_the_descriptor_and_leaves
  _the_login_usable makes the REAL LoginLease.finish fail at its ftruncate step (before its close). Observed state: the
  owner gets the result plus "could not be released cleanly; check this login's status", the descriptor is closed (OS lock
  released), and the lock file stays EMPTY because a sign-in never writes it, so the login is immediately USABLE (a later
  reserve and sign-in succeed, no reconciliation needed). A KeyboardInterrupt from the same step propagates out of the
  entry with the same end state. (A container writer's lock holds content and would refuse as unsettled; sign-in never
  claims, so that case does not arise here.)
- G3: VMLoginController.reserved is set True right after reserve. The entry's handler gives "no sign-in started" only when
  the controller never reserved; an unexpected error after reserve (RuntimeError, LoginBusy, ValueError tested) gets
  "CoCoLo sign-in stopped unexpectedly after it reserved this login; its credentials or binding may have changed. Check
  its status and sign in to this login again before using it." and the writer is released (sign_in's finally).
  Test test_unexpected_error_after_reserve_never_claims_no_sign_in_started.
- Red: G1 and G3 tests failed on 879cbf529 (old wording / "no sign-in started" after reserve). G2 test passed on 879cbf529
  as expected; breakage proof: making finish skip os.close when ftruncate fails (temporary, reverted) turned it red.
- Tests (tools/run-tests.sh): codex test_golive_u21_binding, test_golive_activation, test_lifetime_cap_guard,
  test_golive_logins, test_golive_identity, test_golive_identity_markers, test_golive_git_inventory,
  test_review_verdict_required, test_golive_u21_checklist: 146 OK, 21 s; root test_generate_test_metadata,
  tests.test_s1_launch_metadata: 9 OK, 18 s; parallel_tests --module metadata_errors []; catalogue regenerated twice
  byte-identical (generate_test_metadata.py --catalogue); ruff clean. codex test_runtime_release: expected digest failure
  only, new runtime digest d3c401a44492ef60d20d7cf3dcb48497595ee8d2ecd4f25fe701230ca3320f58 (version primary-owned).
