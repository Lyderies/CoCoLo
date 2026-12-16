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
  (test_no_settings_or_container_route_reaches_the_entry pins that count). A busy writer (LoginBusy from reserve)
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
  test_no_settings_or_container_route_reaches_the_entry.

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
