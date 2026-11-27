# S21 status — BUILD round 1 complete, uncommitted

Branch feat/s21-workspace, base 0cfa25cd. Builder rules and authoritative plan read.
No write children enabled. VERSION and release digests deliberately unchanged.
No existing assertions changed; assertions.md records a new-test fixture correction.

## Order and requirement evidence

1. Wrote docs/requirements/s21.md, tests/requirements/s21.json and initial registry entries.
2. Before implementation, from packages/codex-agents ran
   `PYTHONPATH=../../scripts $PY -B -m unittest tests.test_workspace tests.test_health_workspaces.WriteWorkspaceTests`.
   Red: 18 tests, 0.506s, 21 missing-module/API errors (includes subtests).
3. Implemented workspace.py, then extended the pinned bounded HM-2a remover for HM-2b.
4. Green registry proof: `parallel_tests.py --module codex:tests.test_workspace --module codex:tests.test_health_workspaces`:
   91 tests, 4.7s test phase (workspace 3.3s, health 4.7s; 8.04 job-seconds),
   metadata_errors [], requirement_failures [], failed_units [], exit 0.
   All ten S21 IDs passed. evidence.json preserves the summary inside the repository.
   Catalogue regenerated twice, byte-identical, with 18 S21 checks.

S21-1/2/3/4/5/6/7/8 -> tests.test_workspace.WorkspaceTests.test_S21_<ID>_*.
S21-9/10 -> tests.test_health_workspaces.WriteWorkspaceTests.test_S21_<ID>_*.
Exact names and authorities: s21.md and scripts/test-requirements.json.

## Named checks

- tests.test_workspace, tests.test_health_workspaces, tests.test_hardened_git,
  tests.test_lifetime_cap_guard: 116 tests, 10.640s; only missing new cap registry
  entries failed initially. Now registered; the guard is green.
- Those four plus tests.test_runtime_release and tests.test_refusal_steps:
  133 tests, 10.509s, 132 passed. Sole failure: expected
  test_current_runtime_is_recorded_for_the_current_version, because VERSION and
  digests must remain unchanged. Runtime file-set and ordering assertions passed.
- tests.test_reply_shape_compatibility and tests.test_lifetime_cap_guard:
  10 tests, 0.852s, all green. No database schema, API op-set, trusted record layout
  or closed reason-code union changed; new marker kind is staging-only.
- Ruff on the two changed runtime modules and two test modules: green.
  git diff --check: green. No full suite, merge, commit or socket listener.

## Design and integration boundaries

Hardened Git reads pinned committed blobs, with the existing version/layout gate.
Child objects and index v2 are written directly; host Git never opens child metadata.
Generated child info/attributes disables conversions; tracked bytes remain exact.
A private staging wrapper records ownership and manifest outside repo/ before export.
Crashes retain proof; checked removal observes absence; HM-2b inherits driver-lock
proof, live/pending protection, descriptor safety, bounded removal and retry.

Choice 3 is an explicit size-capped /workspace tmpfs specification. Host staging
is input, not the runtime quota. The future write supervisor must initialize the
repository inside that box, explicitly register HM-2b, and name wrapper paths in
complete live/pending readers before enabling writes. No launch wiring is added.
Optional selected history summaries require explicit approval and a successful
injected durable recorder, strip metadata and obey input/output byte limits.
Context is outside the repository/manifest; default is no history.

## Test environment and primary handoff

The supplied Python resolves to Homebrew and does not load its adjacent venv
packages. Direct tests need PYTHONPATH=../../scripts. For registry generation/proof,
reused local installed test dependencies read-only. Reproduce from the repo root
with the supplied $PY -B and DEPS naming a Python 3.14 site-packages containing the
pinned requirements-test.txt dependencies:

```python
import os, sys
sys.path[:0] = ['scripts', os.environ['DEPS']]
import parallel_tests as p
os.environ['PYTHONPATH'] = os.environ['DEPS']
p.WORKER_ENVIRONMENT |= {'PYTHONPATH'}
p.EXTRA_ENV['claude']['PYTHONPATH'] += ':' + os.environ['DEPS']
# Catalogue: import generate_test_metadata; set sys.argv to
# ['generate_test_metadata.py', '--catalogue']; call main() twice, compare bytes.
sys.argv = ['parallel_tests.py', '--module', 'codex:tests.test_workspace',
            '--module', 'codex:tests.test_health_workspaces']
raise SystemExit(p.main())
```

Bootstrap only supplies test dependencies to harness subprocesses. Product Git's
fixed environment and hostile-environment assertions remain in effect. No shared
interpreter, venv or other worktree was modified.

Primary: review and commit these uncommitted files; rerun named modules on Linux
and macOS. Socket/native integration not attempted here: tests.test_codex_preparation
and tests.test_health_containers (short TMPDIR, clean environment). At integration,
refresh VERSION/digests in the primary release step and rerun tests.test_runtime_release.
Regenerate catalogue twice and run root:test_generate_test_metadata before the
primary full run. No owner decision needed; enabling writes remains S28.
