# Changed existing assertions (local 0.8.107, D1659)

Same pattern as docs/requirements/106/assertions.md.

- test_golive_network_fix1.ProxyFixTests.test_missing_fields_namespace_and_tmpfs_drift_refuse: the loop that deletes each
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
