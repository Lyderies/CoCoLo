# Local package 0.8.107 (D1659, GL-CON-2): proxy read-back and deadline version query on real Podman 6.1

Evidence: reviews/040-104-real-container/d1658-raw.txt (Podman 6.1.0 client / 6.1.4 server, macOS), owner decisions row 1659.
Captured created-not-started proxy copied to packages/codex-agents/tests/fixtures/podman61-proxy-created.json.

## Defect 1 (proxy_unavailable before start): run_network.py `_read_back_problems` (was lines ~598-640)
The read-back compared against shapes Podman 6.1 does not report. Now accepted, each with its security meaning kept:
- CapDrop: `["ALL"]` or any list containing every one of `PODMAN_DEFAULT_CAPABILITIES` (the 11 default capabilities of
  containers.conf, exactly the captured list). Missing even one default capability, non-string entries, `[]`, null: refused.
  CapAdd must be `[]`, Privileged false (unchanged).
- EffectiveCaps / BoundingCaps: `null` or `[]` only while `before_start`; after start exactly `[]` (key must exist).
- SecurityOpt: exactly `no-new-privileges` plus one `seccomp=<path>`. At create (`profile=` passed by `_ensure_proxy_reviewed`)
  the path must equal the private copy just passed; for an existing proxy (reuse, `_proxy_exec`) the path must be
  `<state root>/container-profiles/start-*/seccomp.json` (the private copy a previous start made; it changes every start, the digest
  label already hashes the profile by content). Any other option, a second seccomp option, or another path: refused.
  The old rule (`== ["no-new-privileges"]`) fitted Podman 5, which did not report the profile.
- Tmpfs `/tmp`: string or list of options; the set (without "rw") must equal {size=16777216, rprivate, nosuid, nodev, tmpcopyup},
  no duplicates, no other mount point. "rw" is optional because a tmpfs is writable unless "ro" is given and "ro" is not in the
  set; Podman 5 listed "rw" explicitly (still accepted).
- UsernsMode: "" or "private" (proxy is created with `--userns=keep-id:...`; "private" is a user namespace of its own);
  host / container: / ns: refused. CgroupnsMode: key may be absent (Podman 6.1 omits the default private namespace); any
  explicit value (including null) must be "private". Both justified in the comment above `_ACCEPTED_NAMESPACE_MODES`.
  The Podman documentation was not reachable from this build environment: the justification rests on the real capture and on
  the field being explicit for non-default modes; the reviewer should confirm against Podman 6.1 docs.
- Network: `_networks_of(allow_unassigned=before_start)` accepts `IPAddress == ""` only before start; the egress network must still
  be joined; after start a valid IP is required (unchanged). Other malformed values refuse.
Task container start checks (`container_runtime.effective_start_problems`, `_start_checks`) check Init, environment, mounts and
cgroup limits, none of these shapes: nothing to change there. (`cr.effective_start_problems` is not involved.)

## Defect 2 (start_check_failed, podman_unavailable): `podman version --format=json` from `ContainerRuntime._timeout_backstop`
Cause found in code: the call is built exactly like every other command (`_podman` -> `_call_podman` -> `SubprocessPodman.__call__`
-> `run_guarded`; same argv builder, same `--connection`); `run_guarded` started the command with whatever os.environ the
process held at that call. Podman derives its machine/API socket from HOME and TMPDIR, so when the process environment had
changed (capture: env_changed=['HOME'] and a socket path under the test TMPDIR `/private/tmp/pt...`) the client dialled the wrong
socket for that call. I could not reproduce the real engine (no Podman may be started by this unit); the primary's real
podman-e2e must confirm. Call 3 of the capture shows an unchanged HOME and still failed, so that run might have another
cause: if the e2e still shows the failure the next step is to log TMPDIR/connection at that call.
Fix: `SubprocessPodman` reads the PODMAN_ENVIRONMENT variables once at construction (`MachineBoundPodman` inherits the plain
client's) and, when the process no longer holds them, hands them to `run_guarded(environment=...)`, which runs the command with
exactly those variables. Unchanged environments pass no extra argument (existing fakes keep their signature).

## Tests (all red before the fix, green after)
- test_golive_network_fix1.Podman61ReadBackTests (8 tests: real created and started shape accepted; 19 refusal cases; caps only
  before start; empty IP only before start; look-alike profile paths; tmpfs forms).
- test_container_runtime.PodmanEnvironmentPinTests (4 tests: fake runner records the environment of the version query and of an
  inspect after HOME/TMPDIR changed; machine-bound client keeps it; no override when unchanged; run_guarded really applies it).

## Release bookkeeping
Disabled local package 0.8.107: runtime digest `529311454b33fd271338ee8a7d6b3512db857343b5c20218ffc06b0411812824`;
0.8.106 digest `d9cb54b5...` pinned as previous in the version tests; earlier records kept.
golive_spawn_inventory.json: container_runtime.py module hash and its two spawn sites (the `run_guarded` Popen call gains
`env=process_environment`: a changed call string, intended), plus the run_network.py module hash (no spawn).

## D1665 (evidence d1664-raw.txt, real Podman 6.1.4)
### Fix 1: running proxy read-back (run_network.py `_read_back_problems`, `none_held`)
Real running proxy reports EffectiveCaps and BoundingCaps as null (key present). Now null or [] means none held in both
states; a missing key or any other value still refuses. Privileged, CapAdd, CapDrop rules unchanged.
Red -> green: Podman61ReadBackTests.test_d1665_the_real_running_podman_61_proxy_reports_null_caps_and_reads_back_clean
(red before: 'the proxy holds privileges or capabilities'); negative controls test_d1665_a_started_proxy_that_holds_or_hides_capabilities_is_still_refused.

### Fix 2: deadline version query (`ContainerRuntime._timeout_backstop`, container_runtime.py:1947 `podman version --format=json`)
(a) The query runs in the TEST process through the `ContainerRuntime.runner` the test builds with `real_probe.runner(...)`
(tests/real_probe.py:47; test_container_launch_journal.py:770-772 launcher(); test_container_runtime_2.py:51 setUp), the same
code path as create/inspect (`_podman` -> `SubprocessPodman.__call__`, container_runtime.py:826, env from `_options()` :804).
The difference is WHEN each client is made: class set-up clients (`cr.SubprocessPodman(REAL_PODMAN)`, container_runtime tests
:33-38; test_container_launch_journal.py:735-739) are built before the fixture, with the real HOME. `setUp` then calls
`tests.helper_pins.pin_helpers` (test_container_launch_journal.py:751; helper_pins.py:~226 `owner.located()`), which enters
`ServiceLaunchTests.located` (test_dupd1_service_launch.py:35-40: `mock.patch.dict(os.environ, {'HOME': str(self.home)})`)
for the whole test. The launcher's runner is built AFTER that, so its D1659 snapshot (container_runtime.py:797-801) holds the
FIXTURE home, `pinned_environment_used=False` (snapshot == current), and Podman cannot find its connection configuration under
$HOME/.config/containers, so it falls back to a socket under the lane TMPDIR (exit 125). The raw file scrubs HOME to `~`
by comparing with the process's own HOME, so a fake HOME also prints as `~` (explains why only PATH shows the real home).
I could not run real Podman: the primary's real run must confirm.
(b) No. Production builds one `SubprocessPodman` per process from the service's own environment and hands the same
variables to the detached watchdog (container_launch.py:1188-1189, process_tree.py:1158); nothing in production replaces
HOME between building the client and its calls (the only HOME writers are test fixtures: helper_pins.py:163,
test_dupd1_service_launch.py:39, test_container_stop.py:951). So the product is unchanged; the D1659 environment pin stays.
Fix (test fixture): `real_probe.runner` snapshots the Podman environment at import of real_probe (before any fixture) and gives
the client that snapshot, so every command of a real test client (the version query included) runs in the account's real
Podman environment. Unreadable versions are still reported as not relied on (no product change).
Red -> green: test_container_runtime.RealTestClientEnvironmentTests (red: environment None = fixture's environment).

### Bookkeeping
0.8.107 digest `4ce268613ccacca2ee6904daf3ade007da65fb27de15be22132b0fa80b7c0ddd` (was ecff5931); spawn inventory
run_network.py hash updated; see assertions.md.
