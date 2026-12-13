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
  the pin is `c27d78f8...` (was `d9cb54b5...`, round 1) in test_runtime_release, test_s47d_claude and test_upd0888, and the 0.8.107 digest is recomputed to `ecff5931...` (after the D1663 comment correction in attestation_capture.py).
- test_b4t_native_p69 (floor, assertions, comments, why_not_scenario) and test_b4t_takeover_store: `0.8.106` -> `0.8.107`.
- golive_spawn_inventory.json: hashes of container_runtime.py (module and two sites; the run_guarded Popen call string gains
  `env=process_environment`) and run_network.py.
- No other existing read-back assertion changed: capability, privilege, security-option (`label=disable`, `unmask=ALL`,
  `seccomp=unconfined`), CapDrop `[]`/null, namespace, tmpfs, mounts and network tamper tests are unchanged and green.
