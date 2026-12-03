# Version jump: installed 0.8.74 -> newest build in ONE update (verification, 2026-12-03)

Verdict: WORKS. A project installed from the 0.8.74 source updates straight to int/p7-runahead b7deafd9 (0.8.77) in one
`setup.sh --answers` run with records consent. No intermediate 0.8.75 or 0.8.76 install is needed.

## What was proven (throwaway World under /tmp/claude-501/vjump; live install and services untouched)
- From: commit 46ee2492 (all 275 files of the live install-manifest.json 0.8.74 match this commit byte for byte; e047001a
  differs in store_fence.py, so it is NOT the installed source). To: b7deafd9 (VERSION 0.8.77).
- 0.8.74's own `setup.sh --answers` installed the project; run lifecycle (open orchestration, route, dispatch, close) ran on it.
- Update with `upgrade_records: true`: exit 0, all 9 steps OK ("installed and verified; committed", collector registered, ready).
- Records store 18 -> 19 ran; full copy taken first: `ledger-before-upgrade/learning-schema18-<ms>.sqlite3`.
- Installed manifest version 0.8.77; learning-status reports collector_runtime_version 0.8.77.
- History kept: no ledger row or record id lost (only the setup's own provider-check rows added); record types and counts
  before/after in the test's VJ_EVIDENCE line.
- Probe and the full run lifecycle work on the updated build. `find <project>/.codex -name __pycache__` empty.
- 9451a734 was not run separately: b7deafd9 is VERSION 0.8.77 and contains it.

## Harness findings (not product defects, recorded so nobody chases them)
1. The e2e stand-in interpreter puts `.e2e-bin/boot.py` in the old service's argument line, so the takeover launch proof
   refuses it by design: `The update stopped (predecessor_unproven)` (E2EREAL-1). The test replaces the 0.8.74 service by one
   started as the installer starts it (`replace_service_as_released`), as the existing update_history e2e does.
2. That replacement service must be reaped by the test (`threading.Thread(target=service.wait)`); without it the update
   stopped with `service_stop_failed ... Run ./setup.sh --update` and then `installed bytecode was not proven against a
   fresh compilation ... [Errno 2] No such file or directory: '<digest>'` (the rolled-back state). Both vanish when reaped.
   NOTE for the owner: a real stopped-partway update followed by that proof message is confusing, but it is only
   reachable here through an unreaped zombie child; no product fix proposed.

## Requirements and test (proposal, committed on branch test/version-jump, not registered anywhere)
- VJ-1 update 0.8.74 source -> this build in one setup run exits 0. VJ-2 manifest and status version = this build.
- VJ-3 no row or record id lost. VJ-4 status, probe and run lifecycle work after. VJ-5 no __pycache__ under .codex.
- VJ-6 records store version rises (18 -> 19) and a ledger copy exists.
- Test: tests/test_e2e_version_jump.py, modules `JudgeTests` (red scenes: old version kept, lost row, planted pycache) and
  `VersionJumpTests` (real World, about 60 s). Run by name:
  `TMPDIR=/tmp/claude-501/vjump COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_e2e_version_jump`
- Result: 4 tests OK in 76 s. To adopt: register the module in scripts/test-layers.json, test-stages.json, test-timings.json and
  the requirement ids in tests/requirements/ (not done: proposal only). FROM ref is overridable with COCOLO_JUMP_FROM.
