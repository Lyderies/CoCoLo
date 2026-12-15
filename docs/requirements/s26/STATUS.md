# Container activation status

The package includes the runner controls, login writer, probe and proxy code. Execution stays disabled. See [the pre-activation checklist](U21-CHECKLIST.md) for the separate native, live and owner checks. The activation tests cover direct runner starts, deferred imports and control subcommands.

## First use on a disposable Mac account

Scripted setup and repeat setup passed. Both first tasks reached verification and close with stand-in clients after the positive Claude fixtures supplied the requested permission mode. The four routing checks, both timeouts, client denial and uncommitted input refusal passed in the current-only lifecycle selection.

The original selection passed eight of ten checks. Immediate cancellation had retired the live status by design. The [updated check](../t7/assertions.md) requires a matching cleanup receipt, cancelled history, a stop event, immediate release according to both the service and ledger, and successful recording. The first status returned the exact retirement refusal in a fresh project. All ten current-only checks and the separate control scenario passed on the corrected test branch.

The same revision passed all 47 focused checks. The native selection passed 65 checks including confirmed slot reuse, unconfirmed cleanup retention, subsequent recording and the full ordinary result hold. Two earlier checks for runs with no claim were marked skipped. The affected suite and independent review remain open.

The separate three-project capacity group passed all four checks. Two projects ran three children each. The project limit, machine limit and probe limit each refused excess work. Later submissions succeeded after release. All eight claimed runs showed released slots after close, and the previously refused probe succeeded. The independent guard modules passed 21 checks.

This evidence covers the installed command with stand-in clients. Real container writes and live provider runs remain separate release checks.

# Raw S26 test logs removed from the tree (2026-12-05, decision 1017, publish gate PG-4/PG-19)

The 50 raw unittest logs that the S26 builds wrote here (`test_*.txt`, `r1-*.txt`, `final-*.txt`; first committed
2026-12-04) were removed. The raw logs are kept privately by the owner, verified byte for byte against the commit with a
SHA-256 manifest. No test, script or catalogue reads them; `initial-modules.json` and `r1-verification.json` still name
them as their historical log files. What they recorded:

- Final S26 run (`final-*`): S26 container dispatch 16 tests, S17c provider adapters 25, S14g hold queries 11, prompt stdin
  18, lifetime cap guard 7 and bridge contract boundary 2 passed. Bridge deadline delivery (3) failed in the builder
  sandbox and is on the native rerun list further down this file.
- Fix round 1 (`r1-*`): passed S26 dispatch 31, S20 security 16, logins 8, image 11, S17c adapters 25, reply shape 3,
  refusal steps 15, prompt stdin 18, lifetime cap guard 7, health resources 25, health holds 36, health containers 19,
  contracts 51, container runtime 64 (plus 9 skipped real-podman tests), machine wiring 36 and bridge contract
  boundary 2. Failed in the sandbox (socket and process-tracking limits, not claimed green; native reruns required as
  listed further down): owned execution, container launch journal (4), container recovery (1), dispatch client runtime (5),
  CLI open client runtime (4), bridge deadline delivery (3) and fail-fast runs of bridge, project driver, health
  resources open and container stop.
- First build (`test_*`): S26 dispatch 13, S20 security 16, logins 8, image 11, lifetime cap guard 7, health containers
  19, container runtime 64 and machine wiring 36 passed; owned execution, container stop, container launch journal
  and container recovery failed in the sandbox for the same reasons; the bridge run was interrupted before it finished.

These were builder-sandbox records; acceptance rests on the primary's native runs, not on these logs.

# S26 corrections round 1 (review 040-s26-review-run-20261205-093608) — CURRENT

Branch `fix/s26-r1` from batch/0887 `a1d7c5b7`, worktree `~/Code/temp/cocolo-s26r1`. Code-writing builder (COCOLO-EXCEPTION).
`SETTINGS = None` unchanged; runtime digest NOT refreshed (primary's step). No runner*.py, project_driver.py or S53g guard
file touched. Resume: read this section, `assertions.md` (last section), `GO-LIVE-BLOCKERS.md`, `requirements.md` (last section).

Fixed (each test red on the base, green after; `tests.test_s26_container_dispatch`):
- Worker+verifier MED (a), probe deletes recovery state: `scripts/probe_s26_container.py` `main` keeps its private root and
  prints its path on `CleanupIncomplete`; deletes it only after cleanup is proven (`test_r1_probe_main_keeps_recovery_root_when_cleanup_is_incomplete`
  red: root deleted; `test_r1_probe_main_removes_root_only_after_cleanup_is_proven` guard).
- Worker+verifier MED (b), unbounded flock: `network_policy` waits at most `NETWORK_POLICY_WAIT_SECONDS` (30 s; thread lock and
  OS flock, LOCK_NB polling) then `NetworkPolicyBusy`; launch refuses `invalid_spec` with nothing held; `_attempt` books the
  death proof before a release bounded by `NETWORK_RELEASE_WAIT_SECONDS` (2 s), leaving durable egress records for HM-1
  (`test_r1_network_policy_wait_is_bounded_when_another_process_holds_it`, `test_r1_busy_network_policy_refuses_launch_without_create_or_held_network`,
  `test_r1_gone_stop_is_recorded_promptly_and_hm1_keeps_network_retry_when_policy_busy`; all red: blocked).
- Verifier MED, recover_login inside stop: `ContainerRuntime.stop` fixes the gone result first, then finishes the lease and
  recovers markers, noting failures in `detail`; `LoginStore.recover_container` skips unsafe/vanished files (returned names);
  `ContainerRecovery._settle_gone` never lets marker recovery block settlement (`test_r1_unsafe_login_lock_never_turns_proven_gone_into_stop_failed`
  red: stop_failed; `test_r1_login_marker_recovery_failure_never_blocks_c4_settlement` red: not settled).
- Verifier LOW (native-adjacent), HM-1 touches login-locks while off: `ContainerRuntime(login_recovery=...)`; HM-1 passes
  `settings is not None` (`test_r1_hm1_switched_off_orphan_stop_never_touches_login_locks` red).
- Verifier request, code-level gates: ACTIVATION_BLOCKERS adds `s20_low_b`, `s20_low_c`, `choice6_seccomp_review`,
  `reviewed_image`, `s29a` (identity binding already `identity_login_binding`) (`test_r1_review_gates_are_activation_blockers_in_code` red).
- Verifier LOW, `settings=` bypass: confirmed test/probe-only; the product's one call (`project_driver.py`) passes none,
  pinned by `test_r1_production_launcher_call_never_passes_explicit_settings` (guard, green on base).
- Verifier LOW test hazard: `importlib.reload` removed from `test_default_stays_off_even_with_child_environment_switches`.
- Verifier question "where is C3": the C3 fix (decision 992, commit 1260e635) is an ancestor of this base (batch 0.8.84).

Evidence (venv python 3.14.7, fresh TMPDIR under /private/tmp, COCOLO_SKIP_REAL_PODMAN=1): S26 module red 43 tests,
9 failures, 16.0 s; green 43 OK, 1.6 s. Also green: test_container_runtime 64 (10.6 s), _2 5 skipped, _3 4 skipped,
test_container_stop 55 (32.2 s), test_container_recovery 31 (2.6 s), test_health_containers 19 (0.6 s),
test_container_launch_journal 32 (1.3 s), test_container_machine_wiring 36 (0.3 s), test_s20_logins 8, test_s20_security 16,
test_run_network 49 (1.2 s), test_owned_execution 74 (21.4 s); root:test_generate_test_metadata and
codex:test_lifetime_cap_guard pass; `parallel_tests.py --module codex:tests.test_s26_container_dispatch` metadata_errors [].
Catalogue regenerated twice byte-identical, SHA-256 287c8a1bd763cf447c2d35bf2aa692bad1e140fa313674da8493a0d4b12f626a.
ruff 0.16.3 `check .` and `git diff --check` clean. No new module or requirement ID (new tests use S26-* IDs).
For the primary: `--affected` run and runtime digest refresh before merge.

# Decision 992 — C3 container fence observation validation

Branch `fix/c3-container-fence`, unchanged HEAD `8cfaba02`; uncommitted as requested. Work is confined to
this worktree. `container_launch.py:106` remains `SETTINGS = None`; every S26 activation blocker below remains.
This section supersedes section 3 of the historical round-2 report for the C3 defect only.

## Cause and fix

Container recovery supplies the original journal identity; process recovery supplies None. Previously only
None caused `LearningLedger._settle_unlaunched` to read `launch_observations`, allowing the explicit container
identity to bypass an observation mismatch and commit a denied receipt, abandoned binding and settlement.
At `learning_store.py:8264`, **every fence** now reads the run/project's recorded observation. A differing
explicit identity refuses `claim_denial_invalid`; an absent observation refuses `claim_denial_unavailable`.
The process path still derives its identity from that observation and verifies the whole signed claim request.
Validation precedes receipt/settlement writes. Denial-close handling, record shapes, reason vocabulary and schema
are unchanged; no migration or activation change is needed.

## Red to green evidence

The standalone reproduction is now four real account/project-store regression tests in
`tests.test_account_claim_storage.AccountClaimStorageTests`, registered under existing requirement `L12.7` (C3).
`c3-red.log`: 4 tests / 1.833 s; the container mismatch and missing-observation cases incorrectly succeeded.
The process mismatch and valid stored-settlement replay already passed. `c3-green.log`: all 4 pass / 1.712 s.
Both routes now refuse a mismatched observation with a pending binding, no receipts/claims/capacity consumption,
no denial settlement and the armed project lease unchanged. Both routes refuse a missing observation. Matching
routes replay identical stored settlement bytes without live project evidence; this positive check passed on
the original ledger too. Existing C3/C3d assertions and container class selection are untouched.

`c3-assertion-audit.json` proves all 29 existing account-storage assertions retained, 12 added, none changed or
removed. No new module or requirement ID. `c3-metadata.json` records `metadata_errors: []` and all four links;
the initial missing rationale was corrected with a class-level explanation (`c3-metadata-red.json`).

## Serial verification and native handoff

All named commands ran separately with the brief's venv, `-B`, `PYTHONPATH=../../scripts:tests`,
`COCOLO_SKIP_REAL_PODMAN=1`, `TMPDIR=<scratch> Seconds below are unittest elapsed times.
Full results and rerun command are in `c3-verification.json`; full outputs are the `c3-*.log` files.

| Requested selection | Tests | Seconds | Result |
| --- | ---: | ---: | --- |
| `tests.test_account_claim_storage` | 12 | 45.773 | 10 pass; 2 existing deferred signature tests time out, also failing worker-drain cleanup (4 failure events) |
| `tests.test_lost_run_settlement` | 11 | 2.350 | 3 pass; 8 fail at collector endpoint setup |
| `tests.test_container_recovery.ContainerRecoveryHoldTests` | 3 | 0.723 | inherited C3/C3d and C4 all fail at collector endpoint setup, before their bodies |
| `tests.test_lifetime_cap_guard` | 7 | 0.849 | pass |

The four focused C3 checks pass (1.712 s), as do all 18 denial-recovery tests (18.010 s).
All five audits pass: lifetime-cap guard above, hold-query guard (11 / 1.326 s), test framework (38 / 1.171 s),
terminal release (17 / 0.147 s), metadata generator (5 / 7.875 s). Final verification selections total 126 tests /
79.936 s; the three failing selections are **not** claimed green. Native reruns must include the full first
three requested selections above, including the class-only selection so its inherited C3 tests run.

The two final catalogue generations are byte-identical; SHA-256
`3a74771ae11e0a6ff96a8798663f9655283f95564903f36bbb6786acee09288c` (`c3-metadata.json`).
`ruff check .` passes (`c3-ruff.log`). No full or affected run was started: the required `sysctl vm.swapusage`
preflight was sandbox-denied (memory-pressure query reported 85% free). After the native memory check, the primary
must run from repo root, with no other heavy run active:
`COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch> ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --affected 8cfaba02 --jobs 4`.
All tool/test sessions started here have ended. No real podman, live service, installation or provider call was
used. Global `ps` inventory is sandbox-denied; the primary must audit native orphan test processes by explicit PID,
especially after the signature-worker drain timeouts. No complete process-table verification is claimed.

---

# S26 fix round 2 (last) — uncommitted, switch OFF (historical)

Branch `feat/s26`, HEAD `7a68c185`. No commit, install, real podman, sign-in, provider call, full run or affected run.
Only this worktree was written. `container_launch.py:106` still has `SETTINGS = None`; activation blockers are unchanged.
This section supersedes the historical round-1 status below.

## 1. Keep admission; supply the production login selection in the C4 fixture

S20-6 ([requirement](../s20.md)) requires a nonblocking writer lease before a child uses the selected login,
held through proven container death. Round 1 deliberately moved that reservation before registration and dispatch
slots. S26 uses the selected CoCoLo login for contained dispatch; removing admission's selection check would
reintroduce the MED-1 late refusal. RS-C C4 stops already-recorded containers and settles their original claims;
its recovery path does not reserve a new login or register a new run.

The native failure happened while **opening the initial run**, before there was any lost container to recover
(`reviews/040-s26-build/native-r1.log:503-519`, control worktree; 501 tests / 263.739 s / one failure).
The injected `ContainerRecoveryHoldTests` launcher configured no `login_names`, unlike a production S26 launcher.
Its fixture now explicitly selects `(('codex', 'reader'),)` at `test_container_recovery.py:674`.
`LoginStore.reserve` supplies the disposable private login layout; no credential or sign-in is needed by the fake
client. No C4 assertion changed. Existing socket-free C4 tests also demonstrate recovery without any new admission.

## 2. Login-specific reasons, retained through clients and stored reads

`ContainerLauncher.admit_dispatch` now distinguishes `cocolo_login_unavailable` (invalid, absent or unreadable
selection/layout) and `cocolo_login_busy` (a current/unsettled writer). `RunDriver._admit_container` preserves those
codes instead of replacing both with `history_service_unavailable`. Both are in `HISTORY_REASON_CODES`, the common
validated vocabulary used by history/orchestration/stored-result readers. `refusal_steps.EXACT` tells the user to
check the selected login/private files, or wait for its writer/recovery respectively. The run client accepts their
bounded plain messages, and open refuses with that reason rather than reporting a successful registration.

Red: `r2-red-reasons.log` (33 tests, 0.197 s; six failures and one error, including unavailable code laundering,
stored-read rejection, busy-code laundering, driver-message rejection and open's false success).
Green: `r2-test_s26_container_dispatch.log` (33 tests, 0.195 s).
New checks prove missing selection takes no registration/preparation/dispatch slot or child; a real concurrent
reservation reports the busy code; both codes survive stored-result response validation with specific next steps.
Fixture changes in the three existing MED-1 tests replace `invalid_spec` / `history_service_unavailable` with
`cocolo_login_busy` in mocked refusals. All existing assertions are retained verbatim; see [assertions.md](assertions.md).

No record/table/column or stored-record reason field changed: these refusals precede registration and produce no
new run record. Reason-enumeration, contracts, reply-shape, history/result readers and existing record-copy,
backup, restore, legacy-source and migration modules are included in the serial verification log.

## 3. Base 0.8.83 C3 failure: pre-existing product validation gap, not order/isolation

`test_container_recovery.load_tests` (`:911`) intentionally includes only methods defined on each listed class.
Its normal module run therefore selects only the C4 method from `ContainerRecoveryHoldTests`. Naming that class
directly also selects the two inherited C3 methods from `LostRunAfterStopTests`; this is why the extra failure is
absent from the 501-test module run. Neither inherited test nor the loader was changed or suppressed.

The failing inherited C3 test (`test_lost_run_settlement.py:425`) corrupts `launch_observations.identity_digest`.
Process recovery calls `RunDriver._fence_earlier_call` (`project_driver.py:2672`) with identity **None**, so the
account reads that marker, detects its mismatch with the original signed claim request and refuses.
Container recovery instead calls `_fence_entry` (`:3260`) with the journal's explicit original identity.
`LearningLedger._settle_unlaunched` only reads the observation when identity is None (`learning_store.py:8264`),
so the container route bypasses the same mismatch check and writes a denial settlement. `git show 601207c0`
confirms both decisions already existed in 0.8.83 (`_fence_entry:3242`, `_settle_unlaunched:8264`).

Independent socket-free reproducer [r2_c3_reproduction.py](r2_c3_reproduction.py) uses two fresh real account and
project stores, the same corrupted marker, armed signed storage and no service/child. `r2-c3-reproduction.log`:

| Route | Reply | Run binding | Denial settlements |
| --- | --- | --- | --- |
| Process, identity None | `claim_denial_invalid` | pending | 0 |
| Container, original journal identity | `claim_not_open` | abandoned | 1 |

Run it from `packages/codex-agents` with the requested env plus `PYTHONPATH=../../scripts:tests:.`:
`$PY -B ../../docs/requirements/s26/r2_c3_reproduction.py`.
This deterministically reproduces the invariant difference in isolation; no order/global-state explanation is
needed. Reported as the pre-existing container-path C3 observation-validation defect requested by item 3;
no speculative account/ledger semantics change is included in this final S26 fix round. The C3 assertion remains.

## Verification and native handoff

`r2-verification.json` records each named module, exit and elapsed wall seconds; every module ran in its own
process, serially, with `COCOLO_SKIP_REAL_PODMAN=1`, `PYTHONPATH=../../scripts:tests`, and
`TMPDIR=<scratch> Sandbox recovery stops at collector endpoint creation, before the C4 body, so its
native green result is still required. Full native module reruns must also include the class-only selection to
retain visibility of the item-3 defect. No failing assertion was weakened for sandbox restrictions.

Final named-module verification: **354 tests across 19 modules, 123.808 s wall**, serially; 14 modules pass.
The remaining five modules are not claimed green: collector/socket startup fails in recovery, result-read and
history API; the two migration CLI cases fail when services cannot start and their cleanup is denied `ps`;
installed-backup's content assertions pass but nested fixture cleanup fails on the same denied `ps`.
`r2-backup-cleanup-diagnostic.log` exposes that otherwise-hidden nested `PermissionError`; no test was altered
to bypass process inspection. Native rerun list below preserves every failure for the primary.

| Codex module (`tests.` prefix) | Tests | unittest seconds | Result |
| --- | ---: | ---: | --- |
| test_container_recovery | 31 | 0.412 | native required; 4 real-podman skips |
| test_s26_container_dispatch | 33 | 0.195 | pass |
| test_s20_logins | 8 | 0.115 | pass |
| test_contracts | 51 | 3.268 | pass |
| test_refusal_steps | 15 | 0.344 | pass |
| test_reply_shape_compatibility | 3 | 0.004 | pass |
| test_result_read_api | 31 | 0.799 | native required |
| test_history_api | 31 | 0.961 | native required |
| test_learning_migration | 17 | 21.323 | native required |
| test_learning_source_image | 33 | 2.461 | pass |
| test_learning_source_image_legacy | 7 | 1.945 | pass |
| test_learning_source_transfer | 13 | 4.194 | pass |
| test_account_observation_backup | 2 | 0.377 | pass |
| test_backup_reply_private | 11 | 3.866 | pass |
| test_backup_installed_project | 2 | 0.418 | native cleanup required |
| test_owner_backup_streamed | 20 | 20.036 | pass |
| test_owner_backup_streamed_b | 20 | 19.876 | pass |
| test_large_project_backups | 8 | 21.101 | pass |
| test_claim_denial_recovery | 18 | 15.314 | pass |

Five audits also pass, **10.587 s wall** total (`r2-audits.json`): codex hold-query and lifetime-cap guards;
root test-framework, terminal-release and metadata-generator checks. An initial audit wrapper used the wrong
import path and selected no real tests; the recorded audit results are the serial reruns with each suite's path.
Named metadata runner `--jobs 1 --module codex:tests.test_s26_container_dispatch` passes all 33, **0.9 s execution**,
with `metadata_errors: []`, `failed_units: []`, `budget_failures: []` (`r2-metadata-proof.json`). No new module or
requirement ID was added; the two new checks are registered under S26-REFUSAL.

Two catalogue generations are byte-identical (**6.897 s** combined), SHA-256
`9d6eb0171914d0acd362018fb80b1a477370bd740546004968d6627d73677268` (`r2-catalogue.json`).
`ruff check .` and `git diff --check` pass. All started commands have ended; no test or other command is left
in flight. Cleanup details are in `r2-cleanup.json`. Global `ps` inventory is sandbox-denied, so the primary must
still audit native orphan processes by explicit PID; no complete process-table verification is claimed here.
`r2-final-checks.json` records the unchanged HEAD and final catalogue hash. `r2-assertion-audit.json` compares
assertion-call ASTs with HEAD: recovery retains all 142; S26 retains all 132 and adds 17; none changed or removed.

Primary reruns, **one process at a time**, from `packages/codex-agents`, using the requested venv/env:

- `tests.test_container_recovery` and `tests.test_s26_container_dispatch` (the requested acceptance pair).
- `tests.test_result_read_api`, `tests.test_history_api`, `tests.test_learning_migration`,
  `tests.test_backup_installed_project` (sandbox startup/cleanup failures above).
- `tests.test_container_recovery.ContainerRecoveryHoldTests` separately: item 3's inherited C3 failure is
  expected to remain until its pre-existing product observation-validation gap is resolved; no assertion waiver.

---

# S26 fix round 1 — uncommitted, switch OFF (historical)

Branch `feat/s26`, unchanged HEAD `da3306456cb7f56a913ab6babbd9800b8a6071d5`. Work confined to this worktree.
No commit, install, real podman, provider call, sign-in, full run or affected run. `SETTINGS = None` is unchanged.
The original build handoff below is historical; this section supersedes its assertion and activation notes.

## Findings fixed, with red evidence

| Finding | Acceptance and regression evidence (all in `tests.test_s26_container_dispatch`) | Files |
| --- | --- | --- |
| MED-1 | `test_med1_precreate_errors_release_owned_custody_without_host_spawn`: lookup/lock/stdin failures now return known-no-child refusals, finish both ticket/children custody, and never spawn a host client. Concurrent same-login reservation refuses before registration/preparation/claim/dispatch slots; actual registration test asserts empty run/job maps and no registration submission. Client parser and open-command test preserve the plain reason and refuse success. Red: `r1-red-core.txt`, `r1-red-admission-boundary-lock.txt`, `r1-red-open-reason.txt`. | login_store.py, container_launch.py, owned_execution.py, project_driver.py, client_runtime.py, cli.py |
| MED-2 | `test_med2_restart_active_login_unlocks_only_after_recorded_container_gone`: simulated crash closes the OS fd, restarts journal and runtime without the in-memory lease, and proves the unsettled writer still refuses while stop fails; after OS gone/C4 settlement a new writer succeeds. Red: `r1-red-core.txt`. | login_store.py, container_runtime.py, container_recovery.py |
| MED-3 | `test_med3_probe_binds_real_bridge_plan_through_owned_dispatch`: installed bridge plan, owned ticket/spawn and start_dispatch now execute the real shell/cd wrapper, map schema/context, and keep `-s read-only`. Red: `r1-red-all.txt`, `r1-red-probe-cd.txt`. Native probe also checks the real Codex local read-only sandbox inside seccomp without sign-in; native run remains required. | probe_s26_container.py |
| LOW-1 | `test_low1_probe_attempts_all_cleanup_steps_even_when_each_raises`: stop, network release and proxy stop can each raise; subsequent cleanup, launcher close and journal release are all attempted, and failures are reported. Existing lost-reply cleanup still proves every fake engine effect removed. Red: `r1-red-all.txt`. | probe_s26_container.py |
| LOW-2 | `test_low2_no_effect_custody_transition_holds_registry_lock`: false transition observed under registry lock, previously false. Red: `r1-red-core.txt`. | owned_execution.py |
| LOW-3 | `test_low3_health_and_launch_share_network_policy_lock` and `test_low3_network_policy_lock_excludes_other_process_descriptors`: launch/release and HM-1 use a shared thread lock and the same private OS `policy.lock` across collector/project-host processes. Red: `r1-red-core.txt`, `r1-red-admission-boundary-lock.txt`. | container_launch.py, health_containers.py |
| LOW-4 | `test_low4_stdin_maps_json_escaped_unicode_paths` and `test_low4_refusal_summary_does_not_publish_podman_host_paths`: escaped quotes/backslashes/non-ASCII host paths map into /workspace; summaries redact absolute host paths. Red: `r1-red-core.txt`. | adapters/read_only.py, bridge.py |

Concurrency authority: [S20-6](../s20.md) requires at most one Codex login writer, including refresh/child use,
with a nonblocking OS lock held until container death. PLAN-0.4.0-v2.md S20 also requires refusing a second writer
on one login (primary copy line 573). This round chooses **refusal at admission**, with one configured login per
provider and a plain retry reason. No additional logins or account-equivalence assumptions were introduced.
An admission-only reservation leaves an empty marker under OS lock; a crash before dispatch has no child and
does not strand that login. At runtime claim, `container:<exact-name>\n` is fsynced before create. Recovery only
clears that exact marker with the writer's OS lock free and the recorded container gone. Legacy unbound
`active` markers remain refused for explicit owner reconciliation; they cannot be safely associated by guesswork.
No ledger schema, stored reason enum or account/collector operation changes. Searches found no backup/restore/
move consumers of these login-lock markers. Existing S20 lock/security tests and reply/refusal compatibility
checks cover the changed local representation/protocol handling; no database copier migration is needed.

All three previously missing tests are present: same-login concurrency, restart with active writer lock,
and `test_networked_dispatch_cancel_and_deadline_keep_login_and_network_until_os_gone` (both stop reasons,
populated cgroup retains custody/network, gone notification releases them, next login writer succeeds).
The cancel/deadline coverage passed on first run; it exercises the existing stop path. No lifecycle assertion
was weakened. The **one pre-existing assertion change** is enumerated old -> new in [assertions.md](assertions.md).

## OPEN S26 activation blockers — each is a refusal, none is resolved by this round

`test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access` pins all three blocker IDs and
tests each independently with the other two removed. Merely replacing SETTINGS with a config still refuses
at the production factory before machine/state/engine access. No setting/environment acknowledges these gates.
Dependency-injected primitive tests and the isolated fake-client probe bypass production construction solely
to obtain evidence; they do not establish an admitted provider identity or activate product dispatch.

1. **vm_share_layout — OPEN:** approve and natively prove the production VM shares for host-private bridge
   scratch, selected login and egress records. `launcher_for` still has the host-scratch/MachineSpec layout
   question; no share migration or implicit extra VM share was designed here.
2. **identity_login_binding — OPEN:** define and verify how the admitted identity/client evidence binds the
   exact selected CoCoLo login and its before/after observations. Missing binding is an activation **refusal**,
   never a warning. Explicit login selection and a writer lease are not identity evidence.
3. **s20_low_d — OPEN:** resolve exact Env read-back versus podman-added variables, the unbounded workspace
   walk, and ordinary repositories containing .config/.npmrc/Library. No policy exception was invented here.

Closing any blocker requires a reviewed implementation/test change and native/owner evidence recorded here.
S20 LOW-B/C, Choice 6 security review, reviewed image, S29a, owner sign-ins, both-platform lifecycle L5-L8 and
IP-C remain additional activation requirements. SETTINGS must remain None until accepted activation work.

## Verification and native handoff

Final module results, counts and seconds are recorded in `r1-verification.json` and individual `r1-test_*.txt`
logs. Runs use the requested venv, `PYTHONPATH=../../scripts:tests`, `COCOLO_SKIP_REAL_PODMAN=1` and
`TMPDIR=<scratch> No full/affected run was started. One intermediate 0.190 s red probe run accidentally
overlapped the still-running dispatch-client module after its yielded session was misread; final evidence is
rerun serially. `test_container_stop` uses fail-fast after the known sandbox process-tracking failure, avoiding
the prior build's 334-second repeated timeout run. Full native modules remain necessary; no assertion changes
hide process inspection or socket-bind denials.

Final S26 module: **31 pass, 0.192 s**. The metadata runner also passes all 31 with
`metadata_errors: []`, `failed_units: []`, `violations: []` (`r1-metadata-proof.json`). The new bounded
thread synchronization is correctly registered as **component / integration**, retaining process/socket
prohibitions; `r1-red-metadata-layer.txt` records the initial unit-layer guard failure. Module timing is
registered at 1.0 s. No new module or requirement ID was introduced. Root metadata and framework tests pass.
Two final catalogue generations are byte-identical; SHA-256 is in `r1-catalogue.txt`. `ruff check .` and
`git diff --check` pass.

| Module (`tests.` prefix for codex) | Seconds | Result |
| --- | ---: | --- |
| test_bridge | 0.315 | native required; fail-fast |
| test_bridge_contract_boundary | 0.309 | pass |
| test_bridge_deadline_delivery | 0.006 | native required |
| test_cli_open_client_runtime | 4.959 | native required |
| test_container_launch_journal | 0.187 | native required; 3 skipped |
| test_container_machine_wiring | 0.327 | pass |
| test_container_recovery | 0.642 | native required; 4 skipped |
| test_container_runtime | 10.777 | pass |
| test_container_runtime_2 | 0.000 | pass; 5 skipped |
| test_container_runtime_3 | 0.000 | pass; 4 skipped |
| test_container_stop | 15.021 | native required; fail-fast |
| test_contracts | 3.114 | pass |
| test_dispatch_client_runtime | 115.137 | native required |
| test_health_containers | 0.636 | pass; 1 skipped |
| test_health_holds | 1.640 | pass |
| test_health_resources | 0.298 | pass |
| test_health_resources_open | 0.591 | native required; fail-fast |
| test_lifetime_cap_guard | 0.772 | pass |
| test_owned_execution | 8.452 | native required |
| test_project_driver | 0.376 | native required; fail-fast |
| test_prompt_stdin | 1.008 | pass |
| test_refusal_steps | 0.338 | pass |
| test_reply_shape_compatibility | 0.004 | pass |
| test_run_network | 0.276 | native required; 2 skipped |
| test_s17c_provider_adapters | 0.787 | pass |
| test_s20_image | 0.252 | pass |
| test_s20_logins | 0.124 | pass |
| test_s20_security | 0.074 | pass |
| test_s26_container_dispatch | 0.192 | pass |
| root:test_generate_test_metadata | 7.400 | pass |
| root:test_test_framework | 1.300 | pass |

Native reruns: every row marked native required above, using the full module (omit `-f`), one at a time
from `packages/codex-agents` with the same venv/env. The fail-fast rows are intentionally incomplete;
sandbox refusal is not a passing result. `test_reply_shape_live` is a broad service-driver aggregate,
not run here because it would repeat the same forbidden socket/process boundaries. The primary should
include it with native service verification if treating the driver-message extension as reply-shape work.
No change was made to account/history reply fields or stored reason-code sets.

All started commands have ended. Warning PIDs 14744, 14748, 15460, 15464, 15467 and 15484 were checked by
exact PID and are all absent; no pattern kill was used. This round's leftover scoped temp folders were
removed; pre-existing scratch data was left alone (`r1-cleanup.json`). Sandbox `ps` is denied, so the
primary must still perform the native global orphan inventory; no claim of a complete process-table
audit is made. Nothing is intentionally left running. The primary-only real-podman probe, nested Codex
sandbox, Mac/Linux lifecycle/sign-in/image/share/identity evidence remain unrun activation work.

---

# Original build handoff (historical)

Worktree: `~/Code/temp/cocolo-s26`, branch `feat/s26`, unchanged HEAD `601207c0e0ee1e3e07caca9b166a38ced90e8f07` (0.8.83). No commit, install, provider call, real podman, full run or affected run. The user instruction overrides the generic builder commit rule. No existing test assertion changed or removed; see assertions.md.

## Wired

- The real read-only Codex and Claude bridge adapters bind a provider plan to the original owned execution ticket before spawn. Installed adapters build the in-image command and bounded stdin. Shared custody launches that plan through the selected CoCoLo login, never the host provider executable. Existing S20 command/login primitives retain their previous non-networked default; read-only dispatch explicitly requires its run network.
- Bridge export and control files share one read-only `/workspace` mount; commands run in `/workspace/export`. Settings/schema/system-prompt paths and stdin context paths map into that mount. Codex writes its optional client-side result file only in `/tmp`; its checked final agent-message frame supplies the host result. Off-mode result handling remains unchanged.
- Every dispatched provider container uses the existing labelled, pinned-image/seccomp/init/limits primitive, with its admitted journal token and machine. `RunNetworks.prepare_run` supplies its distinct internal network and proxy environment, with the installed provider allowlist. No network preparation success means no child create and no host fallback.
- Container stop/gone/recovery retain OS/podman/cgroup custody. A transport failure after create triggers a labelled stop, retaining its runtime/login lease/network when gone is unknown. Networks release only after known no-effect or OS death. Reconstructed C4 stops can release their network; HM-1 sweeps leftovers after container disappearance and repairs proxies for live networks.
- Health network sweeps read live journal intents after listing networks, closing the new-launch race. Unreadable live sets refuse removal. Existing project/name/label boundaries and stop budgets remain intact.
- Missing podman produces a plain reason in the host-fenced result summary, which survives the fixed worker's deliberate report filtering. No new ledger schema, account operation or stored reason enum was added.

## Switch and configuration

`packages/codex-agents/native-package/.codex/orchestration/codex_agents/container_launch.py: SETTINGS = None` remains the sole reviewed source switch. No environment variable enables it. A future reviewed `ContainerLaunchConfig` must supply the reviewed image/profile and explicit `login_names` provider/login pairs; `workspace_base` can explicitly name the approved scratch base. The factory otherwise uses the existing host scratch authority. Writable configurations refuse on the S26 dispatch route. No write-path branch was imported or changed.

C1-C4 custody is reused/wired. The plan explicitly assigns C5 billing-probe custody to S27b; this build does not silently activate it. S29a, IP-C and owner sign-in/image evidence remain activation gates.

## Red to green and checks

- `red.txt`: first new module run, 9 tests, 8 errors on absent configuration/guard features; the default-off pin already passed as expected.
- `red-network-health.txt`: health/network live-intent wiring absent (2 errors).
- `red-stdin-bound.txt`: path mapping could grow stdin past its bound (1 assertion failure).
- `red-uncertain-create.txt`: uncertain-create custody flag absent; also caught the probe's missing journal-parent setup. Both fixed.
- `red-plain-reason.txt`: podman reason lost from the fenced result summary (1 assertion failure).
- Final focused module: **17 pass**, including both providers through the actual SETTINGS/factory boundary, OS populated-cgroup retention, a real fake-engine orphan versus a live journal-owned container, no-podman owned bridge refusal without host spawn, mapped bridge files/stdin, Codex stdout result, original/mapped stdin caps, uncertain create custody, proxy repair, and probe cleanup after a lost start reply.
- `metadata-proof.txt`: six named modules, **120 tests passed**, 13.3 s execution; `metadata_errors: []`, `failed_units: []`, `budget_failures: []`. This includes cap preservation (`test_health_holds`), lifetime cap guard, and root framework/terminal release/generator audits. `metadata-final.txt` records the final factory fixture and S20-image rerun.
- Catalogue regenerated twice with `cmp` byte equality; SHA-256 in catalogue.txt. `ruff check .` and `git diff --check` pass. `runtime_files.py` gains no entry and its sorted list is unchanged. The one new byte-cap site is registered with its lifetime and real past-bound test; no old registry value changed.

Completed direct module wall seconds (runner overhead included; detailed logs and JSON beside this file):

| Module (`tests.` prefix) | Seconds | Result |
| --- | ---: | --- |
| test_container_runtime | 10.698 | pass; real-podman cases skipped |
| test_container_runtime_2 / test_container_runtime_3 | 0.088 / 0.088 | pass |
| test_container_machine_wiring | 1.156 | pass |
| test_health_containers | 1.185 | pass; one real-podman skip |
| test_s20_logins / test_s20_image / test_s20_security | 0.308 / 0.610 / 0.315 | pass |
| test_prompt_stdin | 1.213 | pass |
| test_s17c_provider_adapters | 0.781 | pass |
| test_s14g_hold_queries | 1.713 | pass |
| test_bridge_contract_boundary | 0.402 | pass |
| test_lifetime_cap_guard | 0.831 | pass |

## Primary native reruns still required

The sandbox refuses process inspection and socket binds. No assertion was weakened to accommodate it. Known failures include `process_tracking_unavailable`, collector endpoint creation refusal, and `PermissionError` binding loopback. No blanket regression-free claim is made for these modules:

| Module | Seconds | Sandbox result |
| --- | ---: | --- |
| test_container_launch_journal | 0.567 | 4 failures, 3 real-podman skips |
| test_container_stop | 334.030 | 37 failures, 4 real-podman skips; sandbox-driven wait timeouts exceeded the intended 5-minute ceiling; do not rerun here |
| test_container_recovery | 2.085 | 1 collector/socket failure, 4 real-podman skips |
| test_run_network (includes egress proxy) | 0.588 | 15 socket errors, 2 real-podman skips; injected network cases pass |
| test_owned_execution | 22.739 | process-inspection failures; see log |
| test_bridge | incomplete | interrupted after repeated failures; no complete timing or pass claim |
| test_bridge_deadline_delivery | 0.133 | 3 process-tracking failures |

Run these natively, one module/process at a time, from `packages/codex-agents`:

```sh
PYTHONPATH=../../scripts:tests COCOLO_SKIP_REAL_PODMAN=1 TMPDIR=<scratch>   ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest <one module above>
```

`test_bridge_liveness` was not started after the native limitation was established. The initial broad named-module sequence was interrupted during `test_bridge`; no test command remains running. `ps` inventory was itself denied, so the primary must perform the native orphan-process audit by explicit PID under this worktree/test temp root. Never pattern-kill or touch live services.

## Primary-only real-podman probe

`scripts/probe_s26_container.py` uses an existing reviewed digest image and existing CoCoLo VM; it never builds, pulls, signs in, changes SETTINGS or reads persistent owner settings/state. Supply a VM-shared scratch base outside projects and `~/.local/state`:

```sh
~/Code/temp/cocolo-tfvenv/bin/python -B scripts/probe_s26_container.py   --machine cocolo --workspace-base /absolute/existing/shared/scratch
```

Unset `COCOLO_SKIP_REAL_PODMAN` for this primary-only command. On Linux omit `--machine`. The recipe currently has no reviewed output digest, so the probe plainly refuses until the primary completes the image gate; `--image` still must equal the reviewed recipe digest.

All probe state, empty CoCoLo logins, journal, proxy records and workspace live in one temporary root. A harmless fake executable is interpreted inside each hardened container and gets the installed adapter's command options and stdin. It verifies stdin hash, task absence from argv, and denied writes to `/workspace`. Codex finishes normally; Claude stays alive until its own journal entry is removed and real HM-1 removes it. Finally, exact owned containers/run networks/proxy/egress are removed even after a lost start reply. The probe has an injected lost-reply cleanup test. `--help` was checked; the live probe was not run.

Only real podman can prove the Mac/Linux engine labels, network attachment/isolation, effective limits/profile/init/mount behavior, OS/cgroup gone evidence, removal of that running orphan, and complete engine cleanup. Provider authentication/identity and lifecycle flows L5-L8 on both platforms remain primary/owner evidence; this fake-client probe does not claim them.

## Open questions / activation blockers — no guesses

1. The plan requires CoCoLo-only VM shares and CoCoLo login/proxy mounts, but does not specify the final production share layout for the host-private bridge scratch, persistent selected login and egress-record roots. The probe deliberately co-locates temporary roots inside an explicitly shared scratch directory; it does not invent a production migration or additional VM share.
2. The plan does not state how a reviewed selected CoCoLo login is bound to the identity/client evidence used by existing admission and before/after host observations. This build requires explicit login selection, preserves those observations, and makes no claim that a different login is the admitted account. Resolve/verify that binding before activation.
3. Existing S20 LOW-B/C/D (docs/requirements/s20.md; decisions 501/502) are still must-fix-before-enable carry-ins: bind-mounted state/secret descendants, complete proxy read-back/reuse trust, podman-added environment behavior, and bounded/ordinary workspace handling. They are not silently treated as resolved by wiring. Choice 6 seccomp review, reviewed image, S29a, owner sign-ins and IP-C also remain gates.

## C3 security review (Opus, decision 1001): READY-WITH-CORRECTIONS -> corrected
Wording correction: the C3 fix is NOT limited to the container route. The live process driver also fences with an explicit identity
(project_driver.py:1167 `_fence`, :3267 `_fence_entry`, identity = run.identity_digest), so on 0.8.83 with containers off the process
route now also needs the recorded launch observation to match. In normal runs the outcome is unchanged: that identity IS the observation's
own digest (learning_store.py:6870). Evidence: the native 618-test run (D1000) includes test_lost_run_settlement, test_project_driver and
test_container_recovery, all green (sockets work natively; the reviewer's sandbox could not open them).
Edge case (documented, fail-closed): if a run's launch observation is replaced (a second 'before' observation of the same handle,
learning_store.py:6843) the fence is refused with claim_denial_invalid; the driver retries with back-off up to MAX_FENCE_ATTEMPTS
(project_driver.py:1191), then gives its preparation back and the account's timed rule settles the lease — bounded, never stuck.
LOW: the observation check now runs before the "already claimed" shortcut (learning_store.py:8292), so a run whose observation was
replaced cannot get its claimed receipt back through a fence; fail-closed, accepted.

## Raw evidence moved out of the repository (batch 0.8.87, PG-4)

The 56 raw transcripts and records this line committed (logs, red/green runs, metadata JSON) are not public-branch
material (scripts/publish-policy.json `forbidden_additions`). They were copied to
`~/CoCoLo-backups/2026-12-05-s26-raw/` (same relative paths; MANIFEST.sha256, verified byte for byte with cmp and
`shasum -c` before removal) and removed by name. Short summary of each (tests run, result):

- c3-ContainerRecoveryHoldTests.log: 3 tests, 0.723 s, fail (failures=3)
- c3-green.log: 4 tests, 1.712 s, pass
- c3-metadata-red.json: metadata record (JSON)
- c3-red.log: 4 tests, 1.833 s, fail (failures=2)
- c3-ruff.log: ruff output: All checks passed!
- c3-test_account_claim_storage.log: 12 tests, 45.773 s, fail (failures=4)
- c3-test_claim_denial_recovery.log: 18 tests, 18.010 s, pass
- c3-test_generate_test_metadata.log: 5 tests, 7.875 s, pass
- c3-test_lifetime_cap_guard.log: 7 tests, 0.849 s, pass
- c3-test_lost_run_settlement.log: 11 tests, 2.350 s, fail (failures=8)
- c3-test_s14g_hold_queries.log: 11 tests, 1.326 s, pass
- c3-test_s33d_terminal_release.log: 17 tests, 0.147 s, pass
- c3-test_test_framework.log: 38 tests, 1.171 s, pass
- green-before-factory.txt: 16 tests, 0.079 s, pass
- r1-red-admission-boundary-lock.txt: 30 tests, 0.181 s, fail (errors=2)
- r1-red-all.txt: 28 tests, 0.174 s, fail (failures=9, errors=5)
- r1-red-core.txt: 25 tests, 0.142 s, fail (failures=7, errors=2)
- r1-red-metadata-layer.txt: 31 tests, 0.187 s, fail (errors=1)
- r1-red-open-reason.txt: 31 tests, 0.187 s, fail (failures=1)
- r1-red-probe-cd.txt: 31 tests, 0.190 s, fail (failures=1)
- r1-test_run_network.txt: 49 tests, 0.276 s, fail (errors=15, skipped=2)
- r2-backup-cleanup-diagnostic.log: 2 tests, 0.404 s, fail (failures=1)
- r2-c3-reproduction.log: diagnostic transcript, no unittest summary
- r2-metadata-proof.log: diagnostic transcript, no unittest summary
- r2-red-reasons.log: 33 tests, 0.197 s, fail (failures=6, errors=1)
- r2-red-recovery.log: 31 tests, 0.466 s, fail (failures=1, skipped=4)
- r2-test_account_observation_backup.log: 2 tests, 0.377 s, pass
- r2-test_backup_installed_project.log: 2 tests, 0.418 s, fail (failures=1)
- r2-test_backup_reply_private.log: 11 tests, 3.866 s, pass
- r2-test_claim_denial_recovery.log: 18 tests, 15.314 s, pass
- r2-test_container_recovery.log: 31 tests, 0.412 s, fail (failures=1, skipped=4)
- r2-test_contracts.log: 51 tests, 3.268 s, pass
- r2-test_generate_test_metadata.log: 5 tests, 6.859 s, pass
- r2-test_history_api.log: 31 tests, 0.961 s, fail (failures=4)
- r2-test_large_project_backups.log: 8 tests, 21.101 s, pass
- r2-test_learning_migration.log: 17 tests, 21.323 s, fail (failures=2, errors=2)
- r2-test_learning_source_image.log: 33 tests, 2.461 s, pass
- r2-test_learning_source_image_legacy.log: 7 tests, 1.945 s, pass
- r2-test_learning_source_transfer.log: 13 tests, 4.194 s, pass
- r2-test_lifetime_cap_guard.log: 7 tests, 0.783 s, pass
- r2-test_owner_backup_streamed.log: 20 tests, 20.036 s, pass
- r2-test_owner_backup_streamed_b.log: 20 tests, 19.876 s, pass
- r2-test_refusal_steps.log: 15 tests, 0.344 s, pass
- r2-test_reply_shape_compatibility.log: 3 tests, 0.004 s, pass
- r2-test_result_read_api.log: 31 tests, 0.799 s, fail (failures=1)
- r2-test_s14g_hold_queries.log: 11 tests, 1.173 s, pass
- r2-test_s20_logins.log: 8 tests, 0.115 s, pass
- r2-test_s26_container_dispatch.log: 33 tests, 0.195 s, pass
- r2-test_s33d_terminal_release.log: 17 tests, 0.121 s, pass
- r2-test_test_framework.log: 38 tests, 0.936 s, pass
- red-network-health.txt: 11 tests, 0.052 s, fail (errors=2)
- red-plain-reason.txt: 16 tests, 0.079 s, fail (failures=1)
- red-stdin-bound.txt: 13 tests, 0.066 s, fail (failures=1)
- red-uncertain-create.txt: 15 tests, 0.070 s, fail (failures=1, errors=1)
- red.txt: 9 tests, 0.008 s, fail (errors=8)
- test_run_network.txt: 49 tests, 0.482 s, fail (errors=15, skipped=2)

## First task after installation

L5.1 through L5.3 require a working first task on each primary. A fresh setup completed but the lifecycle missed worker or verifier results. Check the first failing step, then apply the same preflight, record, verification and close requirements in each isolated home. No previous test assertion changed.

The first Claude task stopped on a second billing check during the
cooldown. Checking the preliminary replies first showed that the initial
billing check failed on both primaries because the fake client did not
report its permission mode. The four positive test frames now report
the same mode as the bridge fixture. No runtime, timeout, billing rule
or earlier assertion changed. Keep the separate negative tests for
absent and incorrect modes.

Both first tasks passed with their real preflights, result records,
verification and close using stand-in clients. The focused 199 checks
and 34 separate native checks passed. The latter include refusals on
absent and incorrect permission modes. To recheck routing, containment
and stopping without running upgrades, the current-only entry invokes
the registered lifecycle workers and keeps their capture rules.
The separate write-child containment requirement remains open.

## GL-STORE-12 real Podman test setup

The disabled runtime intentionally ships without an approved engine.
Real test setup failed before inspecting the image. The test classes
now capture the fixed local Podman executable for the test lifetime.
Children verify the parent's expected fingerprint before use. Production
engine paths, digest checks, launch approval and image policy stay intact.
The network fixture defers its Podman probe until its real class runs so
importing the fake network cannot start a process during discovery.
No existing test assertions changed. Real execution results pending.

The first real run after engine setup exercised all 23 Podman cases.
Only the two unreachable-engine controls passed. Read-back rejected the
effective environment and writable launches reported invalid requests.
Use the bundled engine variable policy with its existing per-value checks
and the host admission context bound to the test state. Neither the test
workspace nor any container supplies the authority. Retain exact image
values, the real digest and every earlier assertion.

## Real Podman results on the disabled runtime

The focused selection ran 267 checks with no skips or metadata errors.
The earlier run passed 246 including two of the 23 real Podman checks.
The second passed 254 including ten of those 23. Nine failed and four
errored. The two runs are separate. The local Python image cannot prove
that the release image works or either provider can sign in.

The hardened direct launch, init, internal network, selected stop
cases and rejection of misconfigured launches passed. The bridge
reported watchdog unavailability. Two service cases reported startup
refusals and two did not observe an armed watchdog before cleanup errors.
The process-limit test stopped at mount verification. Network proxy
verification, recovery and health checks remain unresolved. No third
fixture repair or activation. Preserve all original assertions and
require normal cleanup before any later run.
