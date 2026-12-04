# S26 read-only children in containers

Authority: PLAN-0.4.0-v2.md S26 (4.8), matrix 3c M3-3, GA-5/11 and CN-1..5; SW-1 reduced RS-C custody; PP-2; owner decision 927.
Base: feat/s26, 601207c0e0ee1e3e07caca9b166a38ced90e8f07 (0.8.83). Worktree only; no commit, install, podman, provider call, full run or affected run.

- **S26-DISPATCH**: With reviewed container configuration enabled, both read-only provider dispatches use installed adapter-owned in-image commands, stdin task delivery, labelled read-only containers, and distinct fail-closed per-run proxy networks; bridge results remain recordable.
- **S26-GONE**: Container custody and its run network are released only after podman and the host cgroup prove gone; a populated cgroup keeps custody through stop retries.
- **S26-ORPHAN**: HM-1 removes an engine container with no live launch intent, respects the canonical project/label/name boundary, and leaves live containers alone.
- **S26-REFUSAL**: Missing podman refuses with a plain reason and no host-process fallback; read-only dispatch cannot enable writable workspaces and failed launches release networks only after known cleanup.
- **S26-OFF**: The shipped reviewed source switch remains SETTINGS = None, independent of child environment, preserving process mode until IP-C.

The primary-only `scripts/probe_s26_container.py` must exercise real podman with temporary state and scratch workspace, installed adapter command options and harmless in-container fake executables, then prove labels, per-run networks, stdin delivery, denied reader writes, OS death and a live orphan removed by HM-1. It must clean every owned container, run network, proxy and egress network. It must never sign in, change the owner's project, use persistent owner state or change SETTINGS.

The source switch is reviewed code, not an environment flag or user/project JSON setting. Activation requires IP-C, S29a, the reviewed image and real Mac/Linux/provider evidence. The separate write branch is outside this unit. C5 billing-probe custody remains S27b as explicitly scheduled by the plan; it is not silently activated here.

Merge bar: no HIGH findings; MED findings on these requirements fixed; LOW/new work recorded for follow-up. Existing assertion changes must be enumerated in assertions.md.

## Fix round 1 acceptance (review da330645)

- MED-1 follows [S20-6](../s20.md): "A Codex login has at most one writer, including login refresh and child
  execution, enforced by a nonblocking OS file lock held until the container is proven gone". The plan's S20
  test also says "a second Codex writer on one login is refused" (PLAN-0.4.0-v2.md S20, primary copy line 573).
  Choose refusal at admission: reserve that exact writer before the driver inserts its registration or takes
  preparation/claim/dispatch capacity. A second same-login dispatch receives a plain retry reason. Do not add
  several logins or assume different selected logins are the same admitted identity.
- S26-REFUSAL: every pre-create login/adapter error is a known-no-child refusal, so owned custody and capacity
  can end; unknown create effects retain custody. The plain reason survives the client and CLI boundary.
- S26-GONE: durable writer markers bind the exact container name before create. Restart recovery clears only
  the matching, OS-unlocked marker after recorded container death proof; unknown death and live writers stay
  locked. Unbound legacy `active` markers require owner reconciliation and are never guessed away.
- S26-DISPATCH / S26-ORPHAN: the primary probe builds both installed bridge plans on a temporary export/control
  tree and passes their owned tickets through spawn and start_dispatch. Independent finally steps attempt
  every owned container, run-network, proxy, attach-process, launcher and journal cleanup and report failures.
  The native Codex step runs `codex -s read-only sandbox linux -- /bin/sh ...` inside the reviewed seccomp
  container without a provider request or sign-in; a failed nested sandbox check blocks native acceptance.
- S26-OFF / S26-REFUSAL: VM share layout, identity-to-login binding, and S20 LOW-D remain three explicit OPEN
  activation blockers. Each independently refuses the production SETTINGS factory before machine/state/engine
  access. Closing a blocker requires a reviewed code/test change and evidence in STATUS.md; no config/env flag
  acknowledges it. The isolated fake-client probe and dependency-injected primitive tests do not activate the
  product. SETTINGS stays None.
- LOW-2/3/4: no-effect custody writes hold the registry lock; S26 launch/release and HM-1 proxy edits share both
  a thread lock and an OS file lock across project-host and collector processes; JSON-escaped bridge paths map
  to /workspace and refusal summaries redact absolute host paths.

One pre-existing probe exception assertion changes with the corrected custody boundary; the exact old/new
assertions and retained cleanup coverage are recorded in [assertions.md](assertions.md).

## Corrections round 1 acceptance (review 040-s26-review-run-20261205-093608, switched-off merge)

- S26-ORPHAN: the primary probe deletes its private root (journal, login markers, egress records) only after every
  owned effect is proven absent; on incomplete cleanup it keeps the root and prints its path (tested through `main`).
- S26-DISPATCH / S26-REFUSAL / S26-GONE: the shared network-policy lock is never waited for without a bound. A launch
  refuses plainly with nothing held; a proven-gone stop is booked before a bounded release and HM-1 keeps the retry.
- S26-GONE: login marker recovery after OS death proof never changes the proof and never blocks C4 settlement; unsafe
  or vanished lock files are skipped (left refused), never raised.
- S26-OFF: HM-1 with the switch off never touches login-locks. S20 LOW-B, S20 LOW-C, the Choice 6 seccomp review, the
  reviewed image and S29a are code-level activation blockers beside the three existing ones; the product's only
  `launcher_for` call passes no explicit settings. Go-live items stay listed in [GO-LIVE-BLOCKERS.md](GO-LIVE-BLOCKERS.md).
