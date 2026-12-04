# S26 fix round 1 — uncommitted, switch OFF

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
