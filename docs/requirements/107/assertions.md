# Changed existing assertions (local 0.8.107, D1659)

Same pattern as docs/requirements/106/assertions.md.

- [SUPERSEDED by D1667 round 1 below] test_golive_network_fix1.ProxyFixTests.test_missing_fields_namespace_and_tmpfs_drift_refuse: the loop that deletes each
  HostConfig field and expects a read-back problem now skips `HostConfig.CgroupnsMode` (old: deleting it must refuse; new:
  an absent CgroupnsMode is accepted because Podman 6.1 omits it for the default private namespace). Every explicit value
  (None, '', host, surprise, container:, ns:) is still refused by the unchanged loop below it, and
  Podman61ReadBackTests covers 'host' and null explicitly. Owner decision 1659 requires this shape; owner/primary to confirm.
- tests/test_run_network.py FakeNetPodman._inspect_view (test fake, not an assertion): `SecurityOpt` now lists every security
  option of the create arguments (was: without `seccomp=`), as Podman 6.1 reports it. Needed because the read-back now
  requires the seccomp option.
- test_runtime_release.test_current_runtime_is_recorded_for_the_current_version, test_s47d_claude VersionRecordTests,
  test_upd0888_older_install_bytecode VersionBumpTests: version `0.8.106` -> `0.8.107`; release suffix list `[-14:]` ->
  `[-15:]` with `0.8.107` appended; (s47d) current digest lookup `releases['0.8.106']` -> `releases['0.8.107']`.
  ADDED: previous 0.8.106 digest pinned and asserted different from current; after merging 0.8.106 round 2 (b4e018f22)
  the pin is `c27d78f8...` (was `d9cb54b5...`, round 1) in test_runtime_release, test_s47d_claude and test_upd0888, and the 0.8.107 digest is recomputed to `4ce26861...` (after the D1663 comment correction in attestation_capture.py).
- test_b4t_native_p69 (floor, assertions, comments, why_not_scenario) and test_b4t_takeover_store: `0.8.106` -> `0.8.107`.
- golive_spawn_inventory.json: hashes of container_runtime.py (module and two sites; the run_guarded Popen call string gains
  `env=process_environment`) and run_network.py.
- No other existing read-back assertion changed: capability, privilege, security-option (`label=disable`, `unmask=ALL`,
  `seccomp=unconfined`), CapDrop `[]`/null, namespace, tmpfs, mounts and network tamper tests are unchanged and green.

## D1665 (real Podman 6.1 running proxy; real-test client environment)
- test_golive_network_fix1.Podman61ReadBackTests.test_unreported_capability_sets_are_allowed_only_before_start, renamed
  `test_unreported_capability_sets_mean_none_held_in_both_states_but_held_ones_refuse`: old: a STARTED proxy whose
  EffectiveCaps or BoundingCaps is null must refuse; new: null (like []) is accepted after start too, because real Podman 6.1.4
  reports null for a running proxy that holds nothing (d1664-raw.txt: Privileged false, CapAdd [], CapDrop all 11 defaults).
  Unchanged in it: a non-empty list or 'none' after start refuses, a missing key after start refuses, and every
  before-start case.
- ADDED: test_d1665_the_real_running_podman_61_proxy_reports_null_caps_and_reads_back_clean and
  test_d1665_a_started_proxy_that_holds_or_hides_capabilities_is_still_refused (non-empty lists, junk values, missing key,
  Privileged, CapAdd, empty CapDrop all refuse after start).
- ADDED: test_container_runtime.RealTestClientEnvironmentTests (test client environment).
- 0.8.107 runtime digest recomputed: `ecff5931...` -> `4ce268613ccacca2ee6904daf3ade007da65fb27de15be22132b0fa80b7c0ddd`
  (only run_network.py changed in the runtime).
- golive_spawn_inventory.json: run_network.py module_ast_sha256 `c700bcd5...` -> `8eb6b7d3...` (no spawn site changed).

## D1667 round 1 (cgroup/user namespace, negative controls)
- test_golive_network_fix1.ProxyFixTests.test_missing_fields_namespace_and_tmpfs_drift_refuse:
  (a) REMOVED the 0.8.107 skip of `HostConfig.CgroupnsMode` in the delete-every-field loop (old round: skipped; new: not
  skipped, so the loop is as strict as before 0.8.107). It stays correct because the test fake (test_run_network
  FakeNetPodman._inspect_view) no longer reports CgroupnsMode, as Podman 6.1 does not; the field the loop now deletes and
  must refuse is `HostConfig.CgroupMode`.
  (b) the namespace value loop: fields extended with `CgroupMode`; the exemption `UsernsMode == ''` (old: '' accepted on a
  started proxy) REMOVED (new: '' refuses on a started proxy; the fake reports "private" for a --userns create).
  Reason: a started proxy has a private user namespace of its own (keep-id); an absent CgroupnsMode alone was not evidence.
- tests/test_run_network.py FakeNetPodman._inspect_view (fake): UsernsMode "" -> "private" when the create has --userns;
  CgroupnsMode "private" removed; CgroupMode "private" added (Podman 6.1 report).
- test_golive_network_fix1.Podman61ReadBackTests.test_real_shape_refusals_keep_their_security_meaning: case 'tmpfs executable'
  (old label, but it removed `nodev`) -> relabelled 'tmpfs nodev missing' (same data); ADDED 'tmpfs nosuid missing', 'tmpfs exec
  added', 'tmpfs noexec added (not the reviewed set)'. Podman61ReadBackTests.created_view overlays CgroupMode too.
- fixtures/podman61-proxy-created.json: HostConfig.CgroupMode "private" added (source: D1667 controls; absent from d1658).
- ADDED tests: test_round1_a_private_cgroup_namespace_must_be_reported_by_cgroupmode,
  test_round1_the_proxy_user_namespace_is_private_once_running, test_round1_list_form_tmpfs_malformations_refuse,
  test_round1_only_the_state_differs_for_a_proxy_in_the_wrong_lifecycle_state,
  test_round1_null_caps_do_not_excuse_an_incomplete_capdrop_after_start,
  test_container_runtime.RealTestClientEnvironmentTests.test_round1_the_test_snapshot_names_exactly_the_product_podman_environment.
- 0.8.107 runtime digest recomputed: `4ce26861...` -> `9d92bce00985bdaccee77bb3fed3d918850c9587b5d938cd25ebed1e48be8658`.
  golive_spawn_inventory.json run_network.py module_ast_sha256 `8eb6b7d3...` -> `ba9a6305bf2370a3d337b8f87400f94cd053e25a8b7df64d787a68e45eee7f25`.

## D1671 round 2
- tests/test_golive_network_fix1.py Podman61ReadBackTests.test_unreported_capability_sets_mean_none_held_in_both_states_but_held_ones_refuse:
  `assertTrue(problems(created_view()))` (created view read as started: also refused on address, userns, profile) -> `assertEqual([LIFECYCLE],
  problems(started_view with only State=created, profile=None))`. Reason: the old assertion was confounded; now only state differs.
- Podman61ReadBackTests.test_round1_only_the_state_differs_for_a_proxy_in_the_wrong_lifecycle_state: last line
  `assertTrue(problems(running, before_start=True, profile=self.profile()))` (also changed the seccomp path) -> a passing created view
  with only State=running, `assertEqual([LIFECYCLE], problems(.., before_start=True))`. Reason: confounded control.
- ADDED: test_container_runtime.RealTestClientEnvironmentTests.test_round2_a_child_gets_the_complete_snapshot_podman_environment_and_no_fixture_only_variable.
