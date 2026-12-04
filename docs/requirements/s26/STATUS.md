# S26 build handoff — uncommitted, switch OFF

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
