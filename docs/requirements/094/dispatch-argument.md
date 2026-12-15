# Intercepted dispatch trusted home argument

In `test_med3_probe_binds_real_bridge_plan_through_owned_dispatch`, the
`start_dispatch` stand-in now resolves the real private fixture login through
`LoginStore(launcher.current_runtime().state_root).login`, using the adapter's
provider and the intercepted launcher's configured login name. This follows
production dispatch's trusted store and login selection rather than reusing the
outer fixture's `reader` home: the probe config selects `probe`.

Both the probe adapter's `container_command` and the real
`CodexAdapter().container_command` receive that same `selected.path` through
the separate `container_home` keyword argument. No home is read from or added
to the request. The real personal-instruction guards remain in place.

Every existing assertion is unchanged, including both real-command comparisons,
workspace and schema mapping, sandbox flags, host-path exclusion, stdin mapping,
the `dispatch reached` refusal, the old-path sentinel and the observed provider.
No other test or production code was changed.

Validation was limited to source and diff inspection. No tests, lint, registry
operations, staging, commits, installs, activation, account access or service
operations were performed. The primary handles validation and commit. No
production blocker was identified by source inspection; runtime behavior is
unverified by this builder.
