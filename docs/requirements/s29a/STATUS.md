# Owner 954: S29a 0.8.83 CI setup correction

Worktree `cocolo-s29a-0883`, branch `fix/s29a-0883`, base `601207c0` (0.8.83).
Changes are uncommitted; no push, Linux, Podman, install or service operation was performed.
The primary must push/run GitHub. **Keep `linux-limits` non-required until two successful runs**, then the owner
owns any ruleset change. The historical instructions below are superseded by that two-run condition.

## Cause and fix

Run 47246522923 used a moving Python tag, resolved it locally, then launched against the production S20 recipe,
whose `output_image` is deliberately null. The runtime correctly refused; no cap was exercised.
`images/ci-limits/recipe.json` now pins the Python 3.12.12 slim-bookworm index and declared ENV; provenance and the
narrow probe-only review are in `images/ci-limits/README.md`. The workflow pulls only that reference.
The checker installs that fixed recipe as `child-image-recipe.json` beside an isolated, byte-unchanged product package
and imports it in a private namespace. The ordinary product review/allowlist and effective-start checks remain active.
The repository's production recipe/copy remain null; no product code or child-accessible bypass was added.
No observed image/ENV is promoted to authority. A fixed Podman hostname accounts for the declared HOSTNAME.
The checker also supplies the bundled profile/digest and private 0700 state/workspace roots required since S20;
the old derived-host profile and missing roots would independently prevent an ordinary product start.

Image refusal is a `setup_error` naming the candidate and real runtime message; it ends the run before further caps or
refusal controls can be misreported. Environment-construction exceptions also produce a failing JSON artifact.
Healthy setup still runs both original refusal controls, requiring cap-specific refusal and container removal.
Temporary package imports, workspace/state files and setup failures are cleaned. Existing assertions changed: **none**
(the fake constructor accepts/captures the real product's additional path keywords). No module/requirement IDs added.

## Evidence

- Requirement amendment precedes tests/code in `docs/requirements/s29a.md` (S29a-6/8, existing S20 review IDs).
- Red first: `red-0883.txt`, four new tests against unchanged code: 5 assertion failures (including subtests),
  2 expected missing/setup API errors. In particular the fake runtime's unreviewed result was `unknown`, not `setup_error`.
- Green: 187 tests across 11 named modules, **one process at a time**, about 15.1 s unittest execution total.
  Includes the complete checker/probes, S20 image/security/test-safety modules and all four workflow-triggered audits,
  plus CI-stages and metadata-generator checks. Exact names/counts/times/environment: `verification-0883.json`.
- Registered checker run: 61 tests, 0.7 s worker; metadata_errors [], failed_units [], requirement_failures []
  (`verification-0883.log`). No full/affected run: the owner's named-module-only brief overrides that general process.
- Catalogue generated twice byte-identically: `catalogue-0883-first.sha256` and `catalogue-0883-second.sha256`.
  `root:test_generate_test_metadata` also verifies deterministic regeneration against the committed catalogue.
- Ruff, identifier scanner and `git diff --check` pass. Red evidence paths were sanitized for publication. All commands/worker sessions started here have completed; no tests left in flight.
  Process-table enumeration is unavailable in this sandbox (`ps`: operation not permitted); no pattern-kill was attempted.

## What GitHub must prove

Only the Ubuntu 24.04 job can prove the digest remains pullable, the runner's exact Podman-added environment and
required probe tools match the review, the bundled seccomp/init work there, cgroup delegation/readability/layout,
actual memory/pids/tmpfs enforcement, both negative refusal controls, and runner git >=2.50.1.
The existing strict first-process/probe identity contract remains unchanged: verify its interaction with S20's `--init`
on the real runner; a mismatch still fails closed and requires follow-up rather than weakening attribution.
No Linux-green or production-image acceptance is claimed by these fake-only tests.

---

# S29a status (Linux rootless-limits CI job)

Branch `feat/s29a-linux-limits` (base `version/0.4.0` 0cfa25cd). Committed locally; NOT pushed; no podman touched on the Mac.
Requirements: `docs/requirements/s29a.md` (S29a-1..8). Registered: `tests/requirements/s29a.json`, `scripts/test-requirements.json`
(regenerated twice, byte-identical), test-layers/stages/timings.

## Built
- `scripts/linux_limits_check.py`: the job's entry point. Starts probe containers through the product's `ContainerRuntime`
  (memory 64 MiB cap vs 320 MiB allocation; pids 32 vs 200 forks; tmpfs 8 MiB vs 64 MiB write), reads enforcement from outside
  (inspect: exit 137 / OOMKilled) and inside (probe result line: EAGAIN, ENOSPC), runs a refusal control (host reports `max` for
  memory.max / pids.max -> the start must be refused and the container removed) and the git floor gate (2.50.1; missing,
  unreadable or below closes it). `--require-enforced` (the job) makes a refused start a failure of the job; exit 0 pass, 1 fail,
  3 skipped (non-Linux, never a pass). `--child-image-git IMAGE` also gates git inside a child image (unused until S20 has one).
- `tests/test_linux_limits_check.py` (fakes, macOS-runnable) and `tests/test_linux_limits_probes.py` (local probe programs); round 2 total 55 tests in the 4 modules run.
- `.github/workflows/ci.yml`: new job `linux-limits` (ubuntu-24.04). All other job names, matrices and the `requirements` job's
  `needs` are unchanged (checked by `test_S29a_8_*`).

## Evidence
- Red first: `red.txt` (script missing -> import error), `red-mutation.txt` (checker that ignores an unenforced cap and uses an
  old git floor: 12 failures + the job tests).
- Green: 4 named modules + `root:test_generate_test_metadata`, `root:test_ci_stages`, `root:test_entrypoint_inventory`:
  48 tests, `"metadata_errors": []`, `requirement_failures: []`, 7.5 s. `ruff check .` clean. `ci.yml` loads as YAML.

## NOT yet proven (needs a push)
The real run on ubuntu-24.04 has never happened: the delegation step (systemd `Delegate=` drop-in, linger, user@ restart,
apparmor userns sysctl) and the python:3.12-slim pull are written from knowledge of the runner image, not observed. The first
run may be red for a setup reason; read the step log (`cgroup.controllers` and `podman info` lines are printed) and adjust.

## Owner steps (exact)
1. Push the branch (`git push -u origin feat/s29a-linux-limits`, RT-20 path or the owner; builders never push) AND open a pull request.
   The workflow runs only on pushes to `main`, `v*` tags, pull-request events and the nightly schedule, so a plain branch push starts nothing.
2. Watch job `linux-limits` in the pull request's checks. Green = every cap enforced, refusal control
   held, git >= 2.50.1. Red names the failing cap or gate in the "FAIL:" lines and the `linux-limits-report` artifact.
3. Required check (owner's ruleset decision, NOT done here): after one or more green runs, add `linux-limits` to the required
   checks of the `main` ruleset (27612772) next to the nine existing ones (`checks`, `unit (ubuntu-latest)`,
   `unit (macos-latest)`, `integration (1)`..`integration (6)`): Settings > Rules > Rulesets > main > Require status checks >
   add `linux-limits`. Required before S26 and IP-C (plan). Do not rename any existing job: the ruleset names them.

## Round 2 (decision 465, Codex review NOT-READY on c8852461)
Three false passes fixed, each reproduced red first (`red-round2.txt`: 5 failures on c8852461):
- memory: needs OOMKilled=true and/or `memory.events` oom_kill > 0 (read from the capped cgroup while the container runs) and
  progress between half the cap and the cap; a SIGKILL alone is "unknown" (fails).
- pids: the probe holds after its fork loop until the host has read `pids.current` and `pids.events`; EAGAIN counts only with
  `pids.current` == cap, existing tasks >= 1, children >= 1 and a `max` event.
- disk: the probe reports mount type, capacity, available space and bytes written; needs tmpfs, capacity == cap and writes
  reaching the available space before ENOSPC (zero progress fails).
- Actions pinning: done in round 3 (below).
- tmpfs start-time read-back recorded as a product follow-up for S20/S26 in `docs/requirements/s29a.md`.
Still unobserved: the real ubuntu-24.04 run (delegation step, image pull, and whether the cgroup is readable at the host path
`/sys/fs/cgroup<CgroupPath>` for the oom_kill/pids reads after a rootless start).

## Findings for the primary
- Disk (tmpfs) cap has no start-time read-back in `ContainerRuntime._start_checks`: see the follow-up in `docs/requirements/s29a.md`.
- `git` in the "Linux CI image" is the runner's git (`git --version` on the host); the child image recipe is S20.

## Round 3 (confirm NOT-READY on 02eae4ce): every claim needs positive, attributable, readable evidence
Red first (`red-round3.txt`): the confirm's four payloads give an overall PASS on 02eae4ce (mib 40 + OOMKilled +
unreadable cgroup through RealEnv; oom_kill=1 from a global OOM; count=1 current=32 max=1; tmpfs avail=4096 written=0);
the new tests cannot build on 02eae4ce, its probes fail 5 probe tests and its workflow fails the SHA-pin test.
- Evidence: `CgroupEvidence` is read on the host from the capped cgroup = the shallowest level at or below the
  container's `CgroupPath` whose `memory.max` / `pids.max` equals the cap (`find_capped`). Events are summed over that
  cgroup's subtree (kernel 6.8 counts a pids event in the forking leaf, newer kernels at the limit). Missing container
  path, counters from outside it, a limit that is not the cap, or any unreadable value -> "unknown" -> FAIL.
- Live handshake (`_HANDSHAKE`, `CgroupWatch`): probe writes `ready` -> host reads the baseline, writes `go` -> probe's
  load, `result.txt`, then `finished`/`saturated` -> host reads again (children still alive), writes `release` -> probe
  ends. No timed wait in the probes; the host's 120 s deadline and `runtime.stop` end a stuck probe (-> error -> FAIL).
- Memory: the probe's child (oom_score_adj 1000) allocates; the first process reports `killed signal=9 mib=N`. Enforced
  only with SIGKILL + `oom_kill` AND `oom` rising in the capped cgroup (global OOM raises only oom_kill) + memory.peak
  (else max sampled memory.current) within 4 MiB below the cap; above the cap -> unenforced. OOMKilled is reported only.
  Half-cap progress heuristic dropped.
- Pids: pids.max == cap, pids.events max rose from the baseline, pids.current at saturation == cap == tasks before +
  children forked (>= 1 each).
- Disk: zero bytes written fails explicitly ("no bytes ... zero progress"), then written >= avail - one page.
- CI: the `linux-limits` job's actions are pinned to commit SHAs with the tag as a comment: checkout 3d3c42e5 (v7.0.1),
  setup-python 5fda3b95 (v7.0.0), upload-artifact cf430e03 (v7.0.2). The job uses no download-artifact, so that pin
  (37930b1c, v7.0.0) has nowhere to go. All OTHER jobs remain tag-pinned (owner choice: they carry the required checks).
- Green: 4 modules (`root:test_linux_limits_check`, `root:test_linux_limits_probes`, `root:test_generate_test_metadata`,
  `root:test_ci_stages`) 66 tests, `metadata_errors: []`, `requirement_failures: []`, 17 s wall; catalogue regenerated
  twice byte-identical; `ruff check .` clean.
Still unobserved on a real ubuntu-24.04 run: whether the host can read `/sys/fs/cgroup<CgroupPath>` (memory.events,
memory.peak, pids.*) for a rootless container, and whether the scope sets `memory.oom.group=1` (then the whole
container is killed, no result is written and memory fails closed as "unknown"; adjust the probe if so).

## Round 4 (decision 472, FINAL): identity, not search; complete comparable snapshots
Red first (`red-round4.txt`, reproducible with `repro-round4-on-2e46f536.py.txt`): on 2e46f536 a 16 MiB descendant
OOM with a stale ancestor peak, a decoy capped subtree (memory and pids) and a counter unreadable at the baseline all
give an overall PASS. All now FAIL (`ReviewRound4FalsePassTests`, RealEnv decoy / descendant / unreadable tests).
- Identity: the probe writes `ready` as `pid=<pid> cgroup=<its /proc/self/cgroup path>`. The host takes podman's
  `State.Pid`, requires its innermost `NSpid` == the reported pid, reads P from `/proc/<pid>/cgroup` (must end with the
  reported path unless that is "/"), and requires P == C (podman's CgroupPath) or C's only child cgroup, with no
  processes of C's own when nested, and the probe alone in P at the baseline.
- One rule for the cap: on C (`memory.max`/`pids.max` == cap) and nowhere below (P's limit `max` when nested).
- Snapshots: a fixed list of each cgroup's OWN files, read at the baseline and again at the hold; any None at either
  point, or different file lists, is unknown. No subtree sums, no search (`read_counter`/`find_capped` removed).
- Memory: C's `memory.events.local` oom rose and P's `memory.events.local` oom_kill rose; usage = C's `memory.peak` reset
  at the baseline through a kept fd (kernel 6.12+) else C's `memory.current` sampled during the load
  (round 5: at every 4 MiB step, in lockstep; see below). `mib 4 -> enforced` kept: the reviewer's payload for it now fails (assertions.md).
- Pids: tasks by identity: P's `cgroup.threads` mapped through `/proc/<tid>/status` NSpid must equal {probe} plus the
  children pids the probe reported (`children` file), count == cap, C's `pids.current` == cap, max event rose.
- Identifier scanner: `scripts/check_identifiers.py` read the kernel's `*.events.local` cgroup file names as `.local`
  hostnames; `events.local` added to `ALLOWED_HOSTNAMES` (red first: new test `test_cgroup_local_event_files_are_allowed`;
  a real `<name>.local` host is still flagged).
- Green: 5 modules (+ `root:test_check_identifiers`) 92 tests, `metadata_errors: []`, `requirement_failures: []`;
  catalogue twice identical; ruff clean; scanner PASS.

### Needs a real ubuntu-24.04 run (implemented fail-closed)
1. Host readability of C/P files for a rootless container (`memory.events.local`, `cgroup.procs`, `cgroup.threads`,
   `pids.*`) and of `/proc/<pid>/status` / `/proc/<pid>/cgroup` for its processes: unreadable -> unknown -> FAIL.
2. crun's layout: probe in C itself or in C's one child (e.g. `container`) with the limit on C. If the runtime puts the
   limit on the leaf instead, or C has other children, the job FAILS with the reason; the rule then needs the owner.
3. Which pids file counts the hit: `P pids.events` (kernels without `pids.events.local`, e.g. 6.8) or
   `C pids.events.local` (newer). If neither rises, pids FAILS as unknown.
4. `memory.peak` reset support (6.12+); otherwise the sampled memory.current must come within 4 MiB of the cap, or
   memory FAILS as unknown. `memory.oom.group=1` (whole container killed, no result) also FAILS closed.

## Round 5 (decision 475; confirm r4 READY-WITH-CORRECTIONS): sampling cadence
(a) The load loop sampled in 200 ms bursts with 200 ms gaps (plus each podman inspect), so the probe's last 100 ms
plateau could be missed (reviewer: 61.5 MiB read as 57.5 -> unknown, a false failure; still fail closed). Red first:
`red-round5.txt` (the reviewer's timing on c814a87b: 57.5 MiB -> unknown with a 0.15 s inspect).
Fix: lockstep instead of a faster poll. After each 4 MiB step the probe's child writes `progress <n>` and waits for the
host's `sampled-<n>`; the host samples C's `memory.current` at that plateau and only then acknowledges. During the
load the host does not idle-sleep: it samples and acknowledges every 20 ms between inspects, and the time an inspect
takes cannot lose a step. Test: `test_S29a_1_every_allocation_plateau_is_sampled_even_with_slow_inspects` (fake
clock, inspects of 0 / 0.15 / 0.5 s: usage = the 61.5 MiB last plateau, enforced) and the probe test
`test_S29a_1_memory_probe_steps_only_after_the_host_sampled_the_last_one`.

### Owner PR checklist: (b) facts only a real ubuntu-24.04 run gives (each fails closed if wrong)
Open the PR for `feat/s29a-linux-limits` (the workflow runs on pull requests), then in job `linux-limits` and its
`linux-limits-report` artifact check:
1. Rootless readability: memory and pids are not "unknown ... unreadable at the baseline/hold" (the host can read the
   container's `memory.events.local`, `pids.*`, `cgroup.procs`, `cgroup.threads`, and `/proc/<pid>/status|cgroup`).
2. C/P layout: no "neither the container's cgroup nor its child", "has child cgroups", "has its own memory.max" or
   "holds processes of its own" reason (crun puts the probe in C or in C's one leaf, the limit on C).
3. Pids event variant: no "... did not rise: the cap refused no fork" (P's `pids.events` on 6.8-style kernels, C's
   `pids.events.local` where present).
4. Memory usage: the enforced detail shows "reset memory.peak" (kernel 6.12+) or "sampled memory.current" within
   4 MiB of the 64 MiB cap; not "reached ... not the cap".
5. `memory.oom.group`: memory is not "did not report a killed allocation" with an empty result (whole container
   killed). If so, the probe needs the owner's decision (for example a child cgroup per allocation).
6. Then the ruleset step above (add `linux-limits` to the main ruleset's required checks) once green.

## Raw evidence removed (decision 1017)

8 raw evidence file(s) were kept in this folder (2026-11-28 to 2026-12-04): red-0883.txt, red-mutation.txt, red-round2.txt, red-round3.txt, red-round4.txt, red-round5.txt, red.txt, verification-0883.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
