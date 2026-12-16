# U21C2 / H-U21C-2 — session 4, 2026-12-17

## Security fix round 2 (LAST; base 6985dbf92, 2026-12-17)

COCOLO-EXCEPTION builder via tools/cocolo-builder.sh; verifier
040-u21c2-confirm1-run-20261217-092105/vresult.json wins over result.json.
Scope exactly N1–N3; no commit, activation or inventory re-pin authorized here.

Red-first evidence before runtime edits (named wrapper, both mandatory guards):
- N1 `test_stopping_write_failure_disables_forwarding_and_retries` RED:
  stopping-write failure returns True instead of retaining custody for retry.
- N2 `test_missing_owner_recovery_orders_policy_owner_then_journal` RED:
  journal.entry executes without the policy flock (BlockingIOError not raised).
  The missing-owner thread timeout was already a refusal because the shared
  NETWORK_LOCK expires first; no new timeout defect is claimed from that test.
- N3 `test_every_trusted_record_caller_refuses_timeouts_and_preserves_completion`
  RED: CONNECT leaks TimeoutError, pending/malformed have no retried record,
  completion has no audit marker. `test_egress_record_timeout_precedes_any_upstream_use`
  RED: create_connection is called before the allow record times out.
- First red wrapper: 29 checks / 10.754 s, 5 failure reports, 2 errors.
  N2 ordering red wrapper: 26 / 8.401 s, 2 failures. Each includes the unchanged
  sandbox activation K2 boot-identity failure. Two intermediate N2 fixture runs
  (8.312 s and 8.563 s) did not establish a new feature red; the latter had an
  invalid helpers fixture call, corrected before the ordering red.
- Follow-up boundary reds before their fixes: 27 checks / 8.361 s,
  `test_stopping_write_has_retry_booked_before_it_can_block` observes retry_at
  missing inside the write; `test_runtime_recovery_reads_owner_only_under_policy`
  observes an unlocked owner scan. Two feature failures plus sandbox K2.
- N3 real-mutex completion/fallback-failure test RED: 26 / 10.484 s,
  audit_required remains False when the refusal append fails; plus sandbox K2.
  Its normal-fallback subcase already preserves the actual completion.
- The same real-lock test's stricter no-false-denial check RED: 26 / 8.757 s;
  the writer emitted a denial before its caller retained the completion. The
  writer now receives explicit completion context, including on its first retry.

### N1–N3 final behavior and evidence

- N1: _attempt retires the registered transport in memory before entering the
  journal, and books retry_at before journal.stopping can block. A JournalError
  or OSError/TimeoutError refuses the attempt, preserves runtime/login custody,
  and retries with backoff. The refused-launch _record_stop write also retires
  any registered transport before writing. Both N1 tests above are green.
- N2 lock order (also at network_policy): **policy lock -> owner record -> launch
  journal**. Owner records have no independent lock: the policy flock serializes
  owner registration, preparation, reload and release; journal gates must never
  be held while acquiring policy. NETWORK_LOCK is the reentrant local policy
  mutex; never nest the OS flock. Runtime recovery scans under policy, releases
  it, then _release_network reacquires and reloads before effects. Missing-owner
  construction and identity/phase reload happen entirely under policy, before
  consulting journal custody. A timeout returns False and retains custody. The
  ordering, runtime-scan and thread-deadline checks above are green.
- N3: pending forward records fail closed before any upstream factory/hook/use;
  egress allow records now precede create_connection. CONNECT and malformed RPC
  record failures remain refusals. Every trusted/egress writer caller explicitly
  retries TimeoutError in the independent bounded refusal log. Completed provider
  exchanges pass completed=True, retain the exact completion decision/reason/run
  on every fallback, and withhold the response on record failure. Each fallback
  row durably marks that run audit_required; the owner also sets its in-memory
  audit_required flag. A failed fallback emits the exact audit row to stderr,
  retaining the original timeout for callers. The four-caller, egress-order and
  actual-mutex/fallback-failure checks are green; no false completion denial.

Verification (COCOLO_SKIP_REAL_PODMAN=1; no native acceptance inferred):
- Affected owner, all 29 non-native transport checks, identity, dispatch, logins,
  network, custody, contract caps and both guards: **261 / 67.778 s**, zero errors;
  only unchanged activation K2 boot identity fails in this sandbox.
- After fallback error handling: owner/non-native transport + guards **99 /
  17.212 s**, same sole K2 failure. Non-socket run_network classes, contract caps,
  review metadata + guards **94 / 20.481 s**, same sole K2 failure,
  metadata_errors=[]. Final completion-context/caller/order/real-lock/contract
  checks + guards: **55 / 11.376 s**, zero errors, only sandbox K2 fails.
- Root generator + launch metadata: **9 PASS / 18.343 s**, metadata_errors=[].
  Catalogue generated twice, byte-identical; exactly ten new check names added.
- Ruff check . PASS; git diff --check PASS. AST comparison against HEAD finds
  zero existing assertion changes. No existing test setup was changed. Only
  N1–N3 runtime, their tests, this status and generated catalogue are edited.
  Inventory pins/proposals are untouched; primary owns the three changed module
  digests (container_launch, egress_proxy, login_proxy). No commit or activation.

### Outgoing hand-off H-U21C2-FIX2-NATIVE (OPEN)

Source: this round's N2 requirement and test_container_launch.py's
_missing_owner_against_process. Receiver: primary, before confirmation review;
proof: native. The two NEW separate-process checks are intentionally UNEXECUTED
in this sandbox, not reported as passing or red:
`test_native_missing_owner_waits_for_separate_process_policy_deadline` and
`test_native_preparation_excludes_missing_owner_recovery_in_another_process`.
Each uses a real forked competing process holding the OS policy lock, an empty
owner cache, a bounded recovery deadline, preserved login/runtime custody, then
actual reconstruction from the durable prepared owner after the other process
releases policy. The preparation case pauses production prepare inside the
registration policy critical section. No record/process cache stands in for it.

Primary must run COMPLETE native modules (plus both guards in every S26 run):
`tests.test_container_launch`, `tests.test_container_stop`,
`tests.test_container_launch_journal`, `tests.test_container_recovery`,
`tests.test_golive_proxy_transport`, `tests.test_run_network`,
`tests.test_health_containers`, `tests.test_golive_orphans`,
`tests.test_golive_custody`, `tests.test_golive_identity`,
`tests.test_s26_container_dispatch`, `tests.test_golive_logins`,
`tests.test_golive_network`, `tests.test_s15_contract_caps`,
`tests.test_lifetime_cap_guard`, `tests.test_golive_activation`.
Retain earlier recovery/hold native obligations below. Primary re-pins and runs
`tests.test_s1_launch_inventory` and `tests.test_golive_git_inventory`; no sink is
added/removed by this round. Primary must also run the registered runner with
`--module codex:tests.test_container_launch` and both mandatory guard modules,
requiring metadata_errors=[]; that full-module process execution is deferred by
the explicit native-primary boundary. Root metadata and review metadata already
validate the complete catalogue here. All earlier live/WS activation blockers
remain OPEN, containers OFF. No full/heavy run was started or left in flight.

### LATER (explicitly not fixed in this round)

Serial listener reads CONNECT head before the peer check; per-forward refresh;
record limit ValueError; abspath key; read_records order; single-writer test
weakness; positive-only M4 test; broad except in _cleanup_stopped; on_gone
listeners firing while cleanup is pending; M4 negative case.

## Security fix round 1 (base 3d8d8279c, 2026-12-17)

Verifier `040-u21c2-security-run-20261217-085137/vresult.json` wins.
Only M1–M5 BLOCKS-MERGE are in scope; no commits authorized. This section
supersedes the earlier sessions' boundary/source-freeze claims below.
Red-first run: owner module plus lifetime/activation guards, 62 checks / 12.603 s,
12 failures and 2 errors (one is the unchanged native boot-identity failure).
M1 competing recovery leaves its prepared network behind; stale no-spawn skips
inspection. M2 journal failure leaves transport ready; cleanup failure clears
retry_at (the follow-up arithmetic error is consequent on that missing retry).
M3 eight contending writers all lose records; each owner attempt creates another
writer; deadline API is absent. M4 certificates occur before root validation.
M5 ps env is None. Listener client_environment secret/auth exclusion already
passes and is retained as independent evidence. Registration lock assertion was
added before code; the separate real-flock registration check was RED (26 tests /
8.386 s, registration plus unchanged boot failure). The additional death-journal
failure was RED (26 / 8.402 s): forwarding was still ready inside journal.stopped;
the other two failures were boot identity and the then-unmoved lifetime-cap key.

### M1–M5 result and evidence

All names below are in `tests.test_container_launch.TrustedLaunchTests`.

| Finding | Red -> green checks and final behavior |
|---|---|
| M1 / R5 | `test_registration_is_serialized_with_preparation`, `test_competing_recovery_reloads_owner_after_preparation_lock`, `test_stale_no_spawn_flag_never_skips_listener_inspection`: registration/reconstruction/phase reload/release share the preparation policy flock; stale cached flags cannot bypass process inspection. |
| M2 / R5 | `test_retirement_write_failure_disables_transport_and_schedules_retry`, `test_death_journal_failure_disables_forwarding_before_write`, `test_each_cleanup_failure_keeps_custody_and_retries_after_death`: forwarding disabled in memory before retirement/death writes; process/transport/reconciliation/lease failures retain custody; retry_stops explicitly retries cleanup even after OS death, respecting backoff. Existing transport cancellation/physical-close tests also pass. |
| M3 / R3 | `test_record_writers_wait_for_ordinary_thread_contention`, `test_record_lock_deadline_records_refusal_elsewhere`, `test_owner_reuses_one_record_writer`: bounded mutex/flock waits; one shared production writer per log; a lost lock refuses and writes a separate bounded rotating `.refused` log, included by read_records. Loss of its independent lock emits the refusal to stderr and raises. `test_record_writers_wait_across_processes` additionally PASS: 3 real forked processes, 12 retained records; 8-thread contention PASS. |
| M4 / R2 | `test_complete_prospective_roots_checked_before_trust_issuance`: complete repository/git/workspace/public-row sources checked before certificates/publication; only the exact prospective CA may be missing; the published public row is then checked against private CA bytes/type/owner/mode before activation and effective-mount validation. |
| M5 / R2,R5 | `test_ps_fallback_uses_only_explicit_minimal_environment`: ps gets PATH=/usr/bin:/bin and LC_ALL=C. `test_listener_start_client_environment_excludes_secrets_and_registry_auth` independently proves the actual SubprocessPodman client snapshot reaches Popen without injected provider/AWS secrets or registry-auth variables. |

No existing assertion changed (AST comparison against HEAD for both edited test
files). D1852 fixture adaptation: InterruptedCompositeTests' synthetic network
owner previously supplied only phase; it now supplies project/token/owner_id,
runtime and read_record's durable snapshot. Its original custody/lease/one-stop
assertions are unchanged and PASS. `lifetime_caps.json` moves the existing byte
rotation obligation from `write` to `_append`, retaining its test, limit count and
ends statement. Exact inventory proposal is `inventory-fix1-proposed.json`:
308 rows before/after, both listener sinks retained; only three module hashes and
the three inherited login_proxy sink rows differ (ps gains env; Popen/OpenSSL call
expressions unchanged). Actual inventory fixtures are UNCHANGED; primary re-pins.

### Final verification and native hand-off

- Named owner/guards: 64 tests / 13.345 s, zero errors; only unchanged native boot
  identity fails; Linux listener test skipped. All new tests, including fork, PASS.
- Broad affected run: 308 / 361.722 s, zero errors, 44 failure reports: 39 native
  stop/watchdog process-identity reports, boot identity, two expected pins, then
  stale metadata and the synthetic custody owner. The last two are fixed below.
  Stop failures occur at process_tracking_unavailable, process-table identity or
  collector/service startup before the behavior under test; no native pass claimed.
- Final runnable affected selection: **309 / 54.469 s, zero errors, 3 failures**:
  exactly boot identity and the two unchanged inventory-pin assertions. Owner,
  custody, identity, dispatch, logins, network, all 29 non-native transport tests,
  six non-socket run_network classes, lifetime/byte caps, S1 inventory and review
  metadata PASS. Linux and real-Podman checks remain explicit skips/exclusions.
- Root generator + launch metadata: **9 PASS / 17.945 s**. Catalogue regenerated
  twice with prepared test Python and byte-identical; initial system Python lacked
  Hypothesis and did not generate the catalogue.
- Registered owner/custody + both mandatory guards: **105 checks: 103 PASS,
  1 native FAIL, 1 Linux SKIP**; elapsed 44.713 s, preflight 13.303 s;
  metadata_errors=[], process_leaks=[], zero layer violations. Only boot K2 fails.
- Ruff check . PASS; git diff --check PASS. No commit, real engine, activation,
  provider, installed runtime or unrelated activation fix. All runs finished.
  Raw transcripts remain `/private/tmp/u21c2-fix1-*` for primary cleanup.

H-U21C2-FIX1-NATIVE — source: this section and verifier stop/sinks/peer rows;
receiver: primary, before fix-round security review; proof: native. Run COMPLETE
modules `tests.test_container_launch`, `tests.test_container_stop`,
`tests.test_golive_proxy_transport`, `tests.test_run_network`,
`tests.test_golive_custody`, `tests.test_golive_identity`,
`tests.test_s26_container_dispatch`, `tests.test_golive_logins`,
`tests.test_golive_network`, `tests.test_s15_contract_caps`,
`tests.test_s1_launch_inventory`, `tests.test_golive_git_inventory`,
`tests.test_lifetime_cap_guard`, `tests.test_golive_activation`, plus retained
H-U21C2-NATIVE modules `tests.test_container_launch_journal`,
`tests.test_container_recovery`, `tests.test_golive_recovery`,
`tests.test_hold_lifecycle`, `tests.test_unfreeze_refusals`,
`tests.test_s14g_hold_queries`. Include root generator/launch metadata and codex
review metadata. Keep COCOLO_SKIP_REAL_PODMAN=1; real-engine/live work remains the
separate primary G3 gate. Status OPEN; sandbox proof is not native acceptance.

### ACTIVATION BLOCKERS (record only; not fixed in this round)

Response body pass-through/reflected credentials; peer address assignment at
start needs live proof; retirement/send synchronization; shared audit lock/log
descriptor checks (type, owner, FIFO/open race and UID mapping); ps output
truncation/marker identity. Durable listener process identity, parent-loss cleanup,
native restart/absence and existing platform/live/WS hand-offs remain open.
Containers stay OFF. Receiver: primary U21 activation acceptance, proof classes
native/live/security review; source: the above verifier's cred/peer/stop/sinks rows.
Stable hand-off H-U21C2-FIX1-ACTIVATION; status OPEN. No item is fixed by this round.

Builder b-u21c2, worktree q19, branch fix/112-u21c2, HEAD 6ec38b905.
All session-2/3/4 changes are UNCOMMITTED as instructed. No activation gate, SETTINGS,
bridge.py, codex_preparation.py, installed runtime, real engine or provider changed.
The two exact original assertion/setup changes are **APPROVED D1849, applied**.

## Current boundary

D1850's exact R4 cancellation replacements and inventory refresh are **APPROVED
D1850, applied**. Every old inventory row and unchanged call string is preserved;
exactly two listener process sinks were added. The ps fallback resolves `/bin/ps`
with realpath, matching Q1773. Old -> new hashes/calls are in assertions.md and
inventory-proposed.json. No assertion or inventory decision is pending.

**Sandbox-runnable acceptance is green; native/live acceptance remains OPEN.**
D1852's R5 replacement is applied and passes through start_dispatch. LoginBusy
persists while an unsafe lock is skipped. Chmod alone correctly retains the
existing reconciliation note; replacing the synthetic lock with a new private
inode (same foreign marker bytes) models reconciliation, then complete_custody
and the original reuse check pass. No runtime change was needed in session 4.
The native-only tests below remain unchanged and are never counted as passing.
No assertion or inventory decision is pending. H-U21C2-WS and H-U21C2-LIVE remain
open; containers stay OFF. Session-4 evidence below supersedes historical runs.

## Requirement evidence

Every acceptance test uses launcher_for + fake engines, admitted journal intent,
reserved/bound real login writer, and start_dispatch. The OS listener boundary is
explicitly doubled for sandbox tests; effective mount/protected-root checks remain
real. No acceptance test starts a transport or releases a network directly.

| Requirement | Red -> current unit evidence | Remaining boundary |
|---|---|---|
| U21C2-R1 | explicit subnet/gateway; distinct inspected workload/listener/proxy peers; cross-run/header/retired refusals; listener death before workload start | Actual Linux process adapter present; real namespace/native proof pending. Mac placement explicitly refuses until trusted guest facts/adapter evidence; no Mac success claimed. |
| U21C2-R2 | one exact public-only RO CA row; checked complete roots; empty/incomplete start/plan refusal; writable effective CA mount rejected before start; every-container private/state/TLS sentinel | Native TLS/process and VM object identity proof pending; VM effective-object refusal remains. |
| U21C2-R3 | HTTPS_PROXY/https_proxy only, fixed public trust environment; C3 policy; shared bounded record format; symlink record refusal | Native concurrent record rotation/real proxy path pending. |
| U21C2-R4 | None and raising hooks cause neither upstream factory construction, verify nor send; invalid TLS never transmits credentials | D1850 cancellation hook-count changes applied; all 29 non-native transport checks PASS. |
| U21C2-R5 | spec/start/plan/partial-network failures; project last-user ownership; nonce-protected foreign-network preservation; timeout/retry/restart; skipped login recovery; listener absence; cancel-before-join; partial pipe writes | Native process death/restart and platform probes pending; no blanket absence proof claimed from doubles. |

Production caller: container_launch.py ContainerLauncher.start_dispatch -> start_provider
-> start -> TrustedRunOwner.prepare; TrustedContainerRuntime's normal effective mount
read-back binds the independently inspected workload peer before start. The owner is
registered durably before preparation, uses a nonce-stamped network, and journals
phases before effects. complete_custody retires the process, cancels/joins forwards,
releases only the owned network, tears down the last-user project proxy, removes
public/TLS material and unlocks, then reconciles/finishes login custody. All locks,
process scans/joins, engine commands and final OS reproof share the remaining deadline.
An unknown/refused/skipped/in-use effect keeps custody and the runtime for retry.
The separate owner journal avoids widening LaunchJournal's closed schema.

## Test-first history and checks (seconds are wrapper longest lane unless stated)

- Committed initial five reds: 30 tests / 8.860 s, five feature failures plus known
  sandbox activation boot-identity failure (session 1, unchanged runtime).
- Seven remaining verifier names added before implementation: 37 / 9.555 s;
  six feature assertion failures, five missing-owner API errors, known boot failure.
- Additional discovered reds before fixes: symlink log 26 / 8.880 s;
  control-thread cancellation 26 / 8.492 s; skipped login recovery 26 / 8.414 s;
  partial pipe write 26 / 8.362 s (missing API); listener death 26 / 8.276 s;
  upstream factory-before-hook 26 / 8.347 s. Each had its own feature red plus
  the known sandbox boot failure (partial-write red was an API error).
- Latest owner/mandatory-guard result is recorded below after final verification.
- Non-native transport selection: 54 / 9.668 s, three unchanged R4 cancellation
  assertions fail plus known boot-identity failure; zero errors. All other selected
  transport checks, including approved TLS wording/order and complete-root setup,
  pass. Two real-socket methods were excluded, not counted as passes.
- Network/proxy/policy/logins/hold + guards: 75 / 11.572 s, same four prior failure
  reports: boot identity, confidentiality for each provider, expected effective-mount
  fixture (protected scratch unknown). No assertion was patched to hide these.
- Journal + identity + guards attempt: 92 / 12.029 s, seven failure reports,
  15 errors, three real-Podman skips; protected scratch and process-tracking sandbox
  boundaries. Shared identity fixture was subsequently extended only with the new
  fake listener boundary and independent workload address, preserving assertions.
- Inventory/metadata/guard run: 46 / 19.303 s; two AST-pin failures, one S1 sink-list
  failure, boot failure, and a then-stale catalogue failure. Catalogue now regenerated;
  inventory pins deliberately await the primary's decision, with no unlisted sink exemption.
- Root metadata + launch metadata: 9 PASS / 18.776 s, metadata_errors=[].
- Registered runner owner + root generator: elapsed 12.336 s, metadata_errors=[],
  process_leaks=[]; rerun after final runtime change is recorded below.
- Catalogue generated twice and byte-compared equal. Lint/diff checks recorded below.

## Outgoing hand-offs

| ID | Source | Exact obligation / proof class | Receiver / stage | Status |
|---|---|---|---|---|
| H-U21C2-ASSERT | assertions.md; inventory-proposed.json | Apply exact D1850 cancellation replacements and inventory refresh; unit | primary / before U21C2 acceptance | CLOSED D1850; all three cancellation tests and both inventories PASS |
| H-U21C2-R5-ASSERT | assertions.md: Additional R5 conflict; test_s26_container_dispatch.py:test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed | Apply retained-custody replacement after skipped unsafe lock and prove reconciliation/retry; unit | primary / before U21C2 acceptance | CLOSED D1852; LoginBusy until reconciliation, complete_custody and reuse PASS |
| H-U21C2-WS | control design DECISION.md:7; container_launch.py start_dispatch | After b-n094 lands explicit contained preparation/shared_workspace, wire the production preparation caller and prove export-only sharing with private control/marker; unit + native | b-n094 then U21C2 integration | TODO H-U21C2-WS; seam absent here, no stub or forbidden-file edit |
| H-U21C2-NATIVE | brief; test_container_launch.py | Full native run of container_launch, container_launch_journal, container_recovery, golive_identity, run_network, golive_proxy_transport, golive_network, golive_logins, s14g_hold_queries, activation, lifetime guard and affected inventories; real process/OS evidence | primary / before review | OPEN; exact socket/process boundary below |
| H-U21C2-LIVE | control LIVE-PROBE-linux.md; login_proxy.ListenerProcess.command | Mac/Linux prove actual gateway process placement, exact workload socket peer, cross-run denial, public trust, credential/key isolation, process/network cleanup, provider compatibility and vm-shares/state-scratch-store-reads-refused/runner-records-unreachable probes; finish trusted Mac placement only on those guest facts; live + owner-live | primary / G3 then pre-activation U21 | OPEN; actual adapter currently Linux-only; Mac refuses. H-N09-2 VM refusal stays mandatory. |

## Native socket/process rerun boundary

New Linux test (real subprocess, pipes, sockets and TLS; only namespace selection
is doubled; SKIPPED on this Mac):
`tests.test_container_launch.TrustedLaunchTests.test_native_trusted_listener_process_tls_and_absence`.
Primary Linux native run must execute it; this does not prove the real Podman namespace.
Mac/Linux live probes remain separate, with containers OFF until all gates are accepted.

The full journal/identity modules also need native rerun: registry attach/process-tree
and boot-identity evidence cannot be established in this sandbox. Native modules are
listed above; errors from these boundaries were not relabeled as feature passes.

### Socket tests deferred to primary native wrapper run

`tests.test_golive_proxy_transport.TransportTests`:
test_native_listener_connect_tls_request_and_stop;
test_native_stop_interrupts_partial_tls_upstream_response.

`tests.test_run_network.ProxyAllowlistTests` (all methods create a real local origin):
test_an_allowed_host_is_tunnelled_byte_for_byte;
test_a_host_not_on_the_runs_list_is_denied_with_403;
test_direct_ip_addresses_are_denied;
test_an_allowed_name_that_resolves_to_a_private_address_is_denied;
test_only_the_allowed_ports;
test_plain_http_requests_are_denied;
test_a_client_from_no_known_run_is_denied;
test_a_missing_or_unreadable_policy_denies_everything;
test_a_changed_policy_takes_effect_on_the_next_connection;
test_an_oversized_or_garbled_request_is_denied.

`tests.test_run_network.RecordTests` (setUp creates a real origin even for file-only tests):
test_every_attempt_is_recorded;
test_the_record_is_bounded_by_rotation;
test_the_proxys_own_health_check_is_not_an_attempt;
test_unreadable_lines_are_skipped_not_fatal;
test_hostile_targets_are_recorded_safely.

RealNetworkTests must stay excluded with COCOLO_SKIP_REAL_PODMAN=1; live-engine
probes belong to the separately authorized primary G3 work, not this native rerun.

## Historical session-2 verification (superseded by session 3 below)

- Final named owner + guards: **51 tests / 9.224 s**, 25 production-entry checks
  PASS, one Linux native process/TLS test SKIPPED; lifetime guard 7 PASS; only
  `OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
  fails because this sandbox cannot establish boot identity. Original five reds
  and all seven required verifier-named checks are green in the runnable unit scope.
- Final registered owner + guards + root generator: **11.751 s elapsed**,
  metadata_errors=[], process_leaks=[]; same known boot-identity failure, with
  native process test explicitly skipped. No native/process pass is inferred.
- Final non-native transport selection: **54 / 9.771 s**, exactly the three
  preserved R4 cancellation hook-count failures plus boot identity, zero errors.
- Final network selection: **75 / 11.572 s**, only the four previously recorded
  sandbox fixture/boot failure reports. Full native modules remain required.
- Root metadata and launch metadata **9 PASS / 18.776 s**; catalogue regenerated
  twice on final source and byte-identical. New test registration is complete.
- Final upstream factory red: **26 / 8.347 s**, then lazy upstream creation made
  the refusing-hook check green without opening even an eager upstream factory.
- Exact final AST old -> new and two S1 sink additions are durable in
  inventory-proposed.json; actual inventory fixtures remain unchanged pending the
  primary decision. The named inventory run's three pin failures remain expected.
- Ruff check . PASS; git diff --check PASS after trailing-blank cleanup.
  All tool test sessions finished; no full/heavy run or native socket run was left
  in flight. Registered runner reports process_leaks=[]. No commit was made.

## Historical session-3 verification (2026-12-17)

- Approved cancellation + inventories + mandatory guards: 38 tests / 19.964 s;
  only the known activation K2 boot-identity failure. All three cancellation tests
  and both inventory modules PASS; no old sink/call was removed or changed.
- Launch/journal/identity/logins/network/hold + mandatory guards: 136 tests /
  21.833 s; zero errors, six failures: five native-only RegistryContainerTests
  listed below and activation K2. Owner production-entry checks, full identity,
  logins, network and hold modules PASS. Linux owner test and three real-Podman
  checks explicitly SKIPPED. No skipped proof is counted as passing.
- Non-native transport (all 29 methods) + guards: 54 tests / 9.878 s; zero errors,
  only activation K2 fails. All elapsed-time/custody/retry/physical-close and
  no-transmission assertions are retained; hook called once before retirement,
  with no further calls after retirement.
- Network non-socket classes + both inventories + guards: 67 tests / 12.197 s;
  zero errors, only activation K2 fails. No real Podman or socket test was run.

### Additional exact native rerun checks

In addition to the socket/process modules listed above, the following sandbox
failures are deferred unchanged (not disabled or relabeled as feature passes):

`tests.test_container_launch_journal.RegistryContainerTests`:
- test_task_stdin_reaches_container_before_attaching_output
- test_a_bridge_launch_runs_in_its_container_and_is_confirmed_once_the_container_is_gone
- test_A2M1_1_the_local_attach_process_gets_no_cocolo_credential
- test_a_container_not_proven_gone_keeps_the_run_held
- test_a_refused_container_launch_never_runs_the_child

All five fail at the real process-tracking boundary (`process_tracking_unavailable`)
before attach; native full module rerun is mandatory.
`tests.test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing`
requires an OS boot identity, which is None in this sandbox.
Full `test_golive_identity` now passes with the fake host scratch setup; rerun it
natively too with the full acceptance module set. Containers remain OFF, Mac
placement/VM object identity still refuse, H-U21C2-WS and H-U21C2-LIVE remain OPEN.

## Historical final session-3 candidate and verification

All changes remain uncommitted. Runtime source is frozen at the AST hashes in
inventory-proposed.json (container_launch: 79aa1b85c4f4ee9c2cb2ea4ee2e93573b49c6e8ebe7860836e4b7b490f2ee79b).
No activation blocker, SETTINGS, bridge.py, codex_preparation.py, real engine,
provider or installed runtime was changed.

Additional R5 reds found through affected tests, then corrected without changing
assertions: missing private authority parents; precise missing-engine/no-create
refusal; retry after registered-but-never-prepared admission; owner cleanup before
runtime-level login finalization/recovery; unknown identity read preserving OS
`gone` instead of becoming `stop_failed`; selected writer retained on skipped
recovery. TrustedContainerRuntime._retire_trusted_owner delegates to the same
bounded _release_network path. Direct finalization takes a fresh OS proof and the
same remaining deadline before retiring the owner; helper/journal guards remain.

Fixture changes and the single remaining proposed R5 replacement are fully listed
in assertions.md. Real TLS stays enabled for the production-entry owner tests;
component fixtures double certificates/processes and retain real filesystem,
protected-root, plan and effective-mount checks. No layer was relaxed.

| Final check | Result and time | Exact remaining boundary |
|---|---|---|
| Registered owner, identity, logins, both inventories, metadata/review, mandatory guards | 119 tests / 37.646 s; preflight 14.071 s; metadata_errors=[], process_leaks=[], zero layer violations | Only activation K2 boot identity fails; Linux owner proof skipped |
| Full non-native transport + guards | 54 tests / 11.955 s; all 29 transport methods PASS | Only activation K2 fails; two native socket methods excluded |
| Full custody module + guards | 66 tests / 44.689 s; custody PASS | Only activation K2 fails |
| Full owner/identity/dispatch/journal/inventories/logins/network + guards | 190 tests / 38.549 s | Five native registry checks, boot K2, unapproved R5 conflict; two transient probe-fixture failures were corrected and retested below |
| Both probe tests + busy-recovery regression + guards, after fixture correction | 28 tests / 9.838 s; all three targeted checks PASS | Only activation K2 fails |
| Full ledger recovery + owner/identity/dispatch + guards | recovery 79 tests / 98.090 s, zero recovery errors | Recovery busy-read failure subsequently fixed and targeted PASS; live-instance monitor case remains native; no native pass inferred |
| Network non-socket selection + both inventories + guards | 67 tests / 12.197 s | Only activation K2 fails |
| Root generator + launch metadata wrapper | 9 PASS / 25.174 s | metadata_errors=[] |

The final inventory refresh preserves every old row, every old call expression and
old row order; only four changed module digests (including OpenSSL's inherited
module digest) and exactly two new listener sinks differ. The ps fallback uses
realpath('/bin/ps'). All three D1850 cancellation checks PASS. Catalogue generated
twice on the final test inventory, byte-identical and equal to the tracked catalogue.
Final ruff check . PASS; git diff --check PASS after documentation completion.

### Native acceptance list (retained from session 3)

Primary must run the complete modules: test_container_launch (including its Linux
native TLS/process method), test_container_launch_journal (five exact registry
methods above), test_golive_identity, test_s26_container_dispatch,
test_golive_recovery, test_golive_proxy_transport, test_run_network,
test_golive_network, test_golive_logins, test_s14g_hold_queries,
test_golive_activation, test_lifetime_cap_guard and both affected inventories.
The full socket-method list above remains exact. Also rerun test_unfreeze_refusals
natively: its broader fixture-consumer run hit 16 collector-endpoint creation
failures in this sandbox; these are service/socket boundaries, not product passes.

Additional exact native recovery check:
`tests.test_golive_recovery.OverlappingRecoveryTests.test_monitor_reaches_deadline_while_launcher_is_live`
expects INTENT_LIVE; this sandbox reports INTENT_UNCERTAIN at the live OS-instance
identity boundary. This remains unchanged, as does activation K2's boot assertion.

## Session-4 final verification (D1852)

No production source, activation blocker, SETTINGS, installed runtime, provider or
real engine changed this session. The four module AST hashes and two added sinks
remain exactly as recorded in inventory-proposed.json. No commit was made.

The approved R5 replacement's first red: 144 tests / 29.151 s, retry after chmod
returned False, plus the known boot-identity failure. Existing GL-ID-4 intentionally
requires a replacement inode after a skip; the test now proves that retention,
then reconciliation and reuse, without changing production behavior. Old -> new
and requirements are recorded in assertions.md.

A broader recovery run exposed 13 setup errors and one effective-mount failure:
RecoveryCase and NetworkLabelTests lacked a trusted fake-host scratch base.
Their setup now supplies their own fixture root, keeping real protected-root,
plan and effective-mount checks and every assertion. The rerun has zero errors;
only its native collector case and mandatory boot check fail.

All codex wrapper runs below include full test_lifetime_cap_guard (7 PASS) and
full test_golive_activation (17 PASS, one native boot-identity failure).

| Final check | Result | Native-only boundary |
|---|---|---|
| Full dispatch, owner launch, identity, logins + guards | 144 tests / 28.405 s, zero errors | Only boot K2 fails; Linux listener method skipped |
| Full custody, network, hold queries, S20 image, both inventories, review metadata + guards | 114 tests / 66.740 s, zero errors | Only boot K2 fails; catalogue metadata_errors=[] |
| All 29 non-native transport methods + guards | 54 tests / 11.623 s, zero errors | Only boot K2 fails; two native socket methods excluded |
| Six non-socket run_network classes and four runnable unfreeze classes + guards | 85 tests / 8.637 s, zero errors | Only boot K2 fails; socket/service classes excluded |
| Full ledger recovery, journal, profiles, container recovery + guards (before scratch fixture fix) | 181 tests / 111.412 s | 13 setup errors + effective-mount failure fixed and rerun below; other eight failures are native-only |
| Full container recovery + guards after scratch fixture fix | 58 tests / 8.870 s, zero errors | Only collector ContainerRecoveryHoldTests and boot K2 fail; four real-Podman skips |
| Registered owner, dispatch, container recovery, inventories + guards | 146 checks: 139 PASS, 5 SKIP, 2 native FAIL; elapsed 22.136 s, preflight 13.975 s | Same collector and boot cases; metadata_errors=[], process_leaks=[], zero layer violations |
| Root generator and launch metadata wrapper | 9 PASS / 19.134 s | metadata_errors=[] |

Full test_golive_recovery: 78 PASS, exactly one native live-instance failure
(listed above); full test_golive_profiles PASS. Full journal: 25 PASS, five native
registry failures and three real-Podman skips. All fixture/setup defects identified
in these runs are resolved; remaining failures require real OS/service evidence.

Catalogue generated twice, byte-identical to each other and the tracked catalogue.
Ruff check . PASS; git diff --check PASS. All runs finished; no heavy/full run
started or left running. Raw evidence remains under /private/tmp for primary cleanup.

### Exact additional native-only checks

The earlier exact listener, socket, five registry, boot K2 and live-instance recovery
lists remain mandatory. Also run:

`tests.test_container_recovery.ContainerRecoveryHoldTests.test_C4_a_lost_services_running_container_is_stopped_and_its_slot_freed_by_the_next_service`
— fails before its body because the real collector endpoint cannot be created.
The complete test_container_recovery module joins H-U21C2-NATIVE's receiving list.

`tests.test_unfreeze_refusals.ServiceRefusalTests` — all 16 methods require the
real collector/service endpoint (session-3 collector-creation failures). Exact names:

- `test_UNF_4_a_live_child_is_refused_and_keeps_running`
- `test_UNF_4_a_failed_process_check_is_refused`
- `test_UNF_4_a_service_that_is_not_this_projects_is_refused`
- `test_UNF_4_a_stop_that_does_not_complete_is_reported_and_nothing_else_changes`
- `test_UNF_2c_the_stop_sent_directly_with_the_current_digest_is_refused_while_a_child_runs`
- `test_UNF_5b_unreadable_service_discovery_is_never_reported_as_not_running`
- `test_UNF_5b_an_unexpected_error_has_a_named_outcome_and_a_use_record`
- `test_UNF_5b_a_stop_the_service_did_not_answer_has_its_own_reason`
- `test_UNF_5b_a_stop_is_reported_only_once_the_host_lock_is_seen_released`
- `test_UNF_1b_a_primary_session_may_restart_the_service`
- `test_UNF_1b_a_review_child_is_refused_with_each_child_marker`
- `test_UNF_1c_a_child_launched_without_any_marker_is_refused`
- `test_UNF_1c_a_child_learns_nothing_of_the_records_and_cannot_push_uses_out`
- `test_UNF_1b_an_unknown_or_mismatched_host_class_is_refused`
- `test_UNF_2b_a_claim_arriving_between_the_proof_and_the_stop_is_refused_and_nothing_stops`
- `test_UNF_5_refusals_are_recorded_and_shown_in_learning_status`

RealNetworkTests, RealContainerLaunchTests and RealRecoveryTests remain excluded
with COCOLO_SKIP_REAL_PODMAN=1. They require separate primary live-engine authority;
they are not sandbox passes. The Linux listener test also requires Linux. Native
socket/process reruns still do not substitute for the Mac/Linux live probes,
trusted VM effective-object evidence or H-U21C2-WS production-caller integration.

## Session 6 — D1852 legacy dispatch fixture sweep (2026-12-17)

Working on committed ae583b6d4, branch fix/112-u21c2; these fixture-only changes
remain UNCOMMITTED. No production code, test assertion, activation setting or real
engine changed. AST comparison against HEAD confirms every assert expression,
assert* call and fail call in all three edited Python files is unchanged.

`ContainerRecoveryHoldTests` and `ContainerRunHoldTests` had the same pre-U21C2
setup: TimeoutPodman/FakeHostFiles plus FakeNetPodman network inspection, but no
trusted gateway listener/certificate boundary or distinct inspected workload peer.
They now call `trusted_network_doubles`, extracted from the already updated
`test_container_launch_journal.fake_launcher`. The existing FakeNetPodman supplies
the requested subnet/gateway read-back; the listener double publishes that gateway
and the workload inspect double supplies the independent .3 peer. Component TLS
files are synthetic, as in the other recovery fixtures. The shared fake_launcher's
`trusted_tls=True` path still generates real certificates. Network preparation,
ownership, journal, filesystem, protected-root and effective-mount checks stay real.

### Grep inventory and disposition

Searched all Python under packages/codex-agents/tests and root tests for
`ContainerLauncher|launcher_for|FakePodman|TimeoutPodman`, then followed
`start_dispatch|start_provider|networks_for|networks_for_runtime`, shared
fake_launcher consumers and inherited/aliased setup methods. Exactly two stale
service-dispatch fixtures were found, both fixed:

| Modules / fixtures | Disposition |
|---|---|
| test_container_recovery.ContainerRecoveryHoldTests | Updated gateway listener/certificate/workload doubles; C4 assertions unchanged. |
| test_hold_lifecycle.ContainerRunHoldTests | Same update; both C3 methods and inherited assertions unchanged. |
| test_container_launch_journal.fake_launcher | Extracted its existing doubles for reuse; existing callers retain their setup. |
| test_s26_container_dispatch, test_golive_identity, test_golive_recovery, test_container_launch | Already use the current shared fake launcher with FakeNetPodman; no stale dispatch fixture. |
| test_golive_results, test_golive_results_fix1, test_golive_results_fix2, test_golive_results_accc | Follow current dispatch/result/transport setup through inherited or aliased fixtures. |
| test_golive_logins, test_golive_profiles, test_golive_custody, test_golive_transport, test_golive_routing, test_golive_scope, test_golive_exchange, test_golive_u21_binding, test_s15_owner_caps, test_s47e_acceptance, test_unfreeze_refusals, test_s20_image | Shared fake_launcher consumers, or deliberate pre-launch refusals; no separate old networked dispatch setup. |
| test_container_stop, test_health_containers, test_golive_orphans, test_container_machine, test_container_machine_wiring, test_golive_activation | Direct launcher fixtures exercise low-level start/stop/recovery, machine selection or gate refusals; no old provider dispatch needing these doubles. Real-engine fixtures remain unchanged. |
| test_container_runtime, test_test_receipt, test_golive_identity_markers, test_golive_s20d, test_health_vm, test_run_network, test_golive_network, test_s20_security | Remaining fake-engine grep hits test primitives/network components or identity checks, not an old ContainerLauncher provider dispatch. |

### Verification and native hand-off

- Socket-free probe invoked each of the **two actual updated setUp methods**, with
  only the parent service bootstrap replaced by private project/state folders.
  For each: real launcher_for, sign-in binding, admission/before observation,
  start_dispatch and stop all completed over fake engines. Both printed STARTED
  and stop=True. This proves fixture network preparation, not service recovery.
  Probe: /private/tmp/u21c2-s6-exercise.py.
- Registered owner launch, identity, dispatch, lifetime guard and activation run:
  **140 checks: 138 PASS, 1 SKIP, 1 FAIL**; elapsed 21.177 s, preflight 13.528 s,
  metadata_errors=[], zero layer violations. Only the unchanged activation K2
  boot-identity assertion fails; Linux listener proof is skipped on Darwin.
  Evidence: /private/tmp/u21c2-s6-fixtures.json.run.json and matching .log.
  Initial system-Python attempt lacked Hypothesis at discovery; rerun used the
  prepared cocolo-tfvenv interpreter and completed as above.
- Ruff on all three edited Python files PASS; git diff --check PASS.

Primary native run must include the complete **tests.test_container_recovery**,
**tests.test_hold_lifecycle** and **tests.test_container_launch_journal** modules,
plus the existing H-U21C2-NATIVE list. In particular rerun unchanged C4
`ContainerRecoveryHoldTests.test_C4_a_lost_services_running_container_is_stopped_and_its_slot_freed_by_the_next_service`
and both C3 methods of `ContainerRunHoldTests`:
`test_C3_a_cancelled_run_frees_its_slot_once_its_container_is_gone` and
`test_C3_a_container_that_does_not_stop_keeps_its_slot_until_a_retried_stop_proves_it_gone`.
Their real service/socket lifecycle cannot be established by this sandbox probe;
none is counted as a native pass. All earlier native/live hand-offs remain open.

## Activation register (independent decision reviews/040-u21c2-decision-run-20261217-095805: A, accepted dark for 0.8.112)
The runner stays OFF until G4 proves every item. Kept: all items above (round-1 security, native, H-U21C2-WS, H-U21C2-LIVE).
UAB1 non-timeout OSError on the completion record (e.g. unsafe record file) must write a refusal row and set audit_required.
UAB2 audit_required owners and .refused rows need a consumer: hold, alert or reconciliation.
UAB3 post-send outcomes (timeout, retirement, deadline cancel, non-2xx) after an upstream exchange must still leave a completion
     record; completion logging under the lifecycle mutex.
UAB4 proof that no journal method or custody callback re-enters network_policy (lock order inversion), and that the launcher
     _network_lock is reentrant where start's failure path calls _release_network.
UAB5 RecordLog._append must check the os.write count (complete audit writes).
UAB6 promote the LATER list to activation: CONNECT head read before the peer check, per-forward refresh, record limit ValueError,
     abspath key, read_records order, single-writer and positive-only M4 test gaps, broad except in _cleanup_stopped, on_gone
     firing while cleanup is pending, outer-lock documentation (record.lock, _network_lock), uncaught journal.stopped OSError,
     duplicate refusal rows, completion string match, _attempt early return not refreshing retry_at.
UAB7 a separate check of the read-only provider dispatch gate, journal gate, custody callbacks, network manager internals and
     _network_lock construction; native and live evidence for placement, process identity, cleanup and peer isolation.
