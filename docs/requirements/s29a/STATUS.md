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
- `tests/test_linux_limits_check.py` (25 tests, fakes, macOS-runnable) and `tests/test_linux_limits_probes.py` (5).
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
1. Push the branch: `git push -u origin feat/s29a-linux-limits` (RT-20 path or the owner; builders never push).
2. Open the Actions run for that push (or its PR) and watch job `linux-limits`. Green = every cap enforced, refusal control
   held, git >= 2.50.1. Red names the failing cap or gate in the "FAIL:" lines and the `linux-limits-report` artifact.
3. Required check (owner's ruleset decision, NOT done here): after one or more green runs, add `linux-limits` to the required
   checks of the `main` ruleset (27612772) next to the nine existing ones (`checks`, `unit (ubuntu-latest)`,
   `unit (macos-latest)`, `integration (1)`..`integration (6)`): Settings > Rules > Rulesets > main > Require status checks >
   add `linux-limits`. Required before S26 and IP-C (plan). Do not rename any existing job: the ruleset names them.

## Findings for the primary
- Disk (tmpfs) cap has no start-time read-back in `ContainerRuntime._start_checks` (memory, pids, cpu do), so a tmpfs size that
  is not enforced is caught only by the write probe (S29a-3), not refused at start. A start-check for the tmpfs size is a
  product change outside this step.
- `git` in the "Linux CI image" is the runner's git (`git --version` on the host); the child image recipe is S20.
