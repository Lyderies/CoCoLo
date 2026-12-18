# G4 E2 — UAB4 lock order

Incoming ID: UAB4, activation register lines 12–13 in
reviews/040-g4-briefs-a/u21c2-activation-register.md.txt;
review reviews/040-g4-briefs-a-run-20261218-125951. D1849 permits pin updates.

## G4E2-ORDER

Canonical order: launcher `_network_lock` / shared process `NETWORK_LOCK`
(the SAME reentrant lock) -> `network_policy` OS flock -> owner record
read/publication -> launch journal (including its `_gate`, if needed).
Owner records have no separate mutex. Journal reads need not acquire `_gate`.
Preparation/per-token/stop locks may be outer locks; short map locks must not
span calls or waits. This unit does not change Cd's preparation/alias logic.
Journal methods and custody callbacks reached while policy is held must never
enter `network_policy`, acquire an earlier lock, or nest the non-reentrant flock.
Reacquiring the shared process RLock before entering policy is permitted only
outside journal/custody callbacks, and does not permit nesting OS flocks.

Introspect policy bodies, reachable owner methods and custody_guard assignments;
recursively enumerate journal methods and callback methods, including private
and module-level helpers (in container_launch.py and launch_journal.py). Resolve
renamed imports and local bindings of network_policy and NETWORK_LOCK; reject
direct earlier-lock acquisition through with/acquire as well as policy reentry,
including branches not executed by the dynamic witness. Calls passing a resolved
earlier-lock-bearing argument must be rejected conservatively when helper
argument bindings are not propagated, including positional/keyword arguments
and aliases on unexecuted branches. Require set equality between discovered and
executed module helpers, as for journal methods and custody callbacks.
Exercise owner.stop
with both absent and owned/present networks and assert held lock order at release.
Exercise the real journal and installed custody callback with recorded acquisitions. A deterministic mutation must fail for policy reentry and for
reverse journal-gate -> policy acquisition. Fakes and private temporary state only.

## G4E2-REENTRANT

`ContainerLauncher._network_lock` is reentrant. The production start failure
path after acquiring network custody calls real `_release_network` while that
same thread holds `_network_lock`. Require successful nested acquisition,
successful release and owner removal, matched acquire/release counts, and a
successful acquisition by a different thread afterwards. A timeout or a change
to start's control flow is not a substitute. Demonstrate RED with a plain Lock.

Merge bar: both requirements green, specified affected modules and metadata
checks run, no activation, no real engines/sign-ins, no Cd alias/stop changes.

## Introspected inventory at batch/0.8.114

Journal roots: `entry`, `entries`, `custody_closed`. Transitive journal methods:
`_entry_or_unknown`, `_names`, `_path`, `_read`, `_window`, `custody_closed`,
`entries`, `entry`, `marker_path`. The method inventory is supplemented by the
recursively discovered module-helper closure, including `_read_entry` and validation helpers. Methods execute under
instrumented policy custody, including the legacy version-1 marker branch and
open/closed helpers.

Installed runtime custody callback: `ContainerLauncher._custody_release_allowed`,
reached through production `ContainerRuntime._login_custody_closed`. Indirect
ProxyTransport owner callbacks: `TrustedRunOwner.stop`, `recover`, `before_unlock`;
their production bodies also execute under instrumented policy custody.
Conservative owner-method introspection includes `__init__`, `before_unlock`,
`bind_workload`, `check_public_certificate`, `phase`, `prepare`, `read_record`,
`record_attempt`, `recover`, `release`, `stop`. Every branch of every enumerated
owner/journal/custody method and reachable module helper is inspected for resolved
policy reentry and direct earlier-lock acquisition. No list of
journal helpers is substituted for introspection; discovered and executed method
sets must agree. The explicit inventory above records the current closure.
