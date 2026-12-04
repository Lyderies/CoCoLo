# S21 security review corrections — round 2 complete, uncommitted

Base/head remains 9ce498f0. Read BUILDER-RULES-0.4.0.md and the complete
RESULT-security.md. User overrides the builder commit rule: no .git writes,
no commit and no sockets. All runtime and test changes are left for primary review.

Requirements were extended first with S21-6a/5a/6b/5b/6c/8a/10a, then new tests
were run red on unchanged runtime before implementation. Additional tests for
post-materialization admission and deferred cleanup retry were also shown red
before their fixes. The final 15 regressions were replayed against all three
runtime modules loaded verbatim from `git show 9ce498f0`; every regression is red
(16 failures plus 2 missing-API errors, including mount subtests). See
[security-round2-red.txt](security-round2-red.txt). The held-lock fixture uses a
real LaunchJournal and confirms its lock remains held before and after removal.

| Finding | Sub-ID | New tests (all red on base -> green) |
|---|---|---|
| MED-1 | S21-6a, S21-5a | held_driver_lock_removal; lock_proof_rejects_wrong_released_forked_and_changed_markers; staging_count_and_bytes_recover_past_limit; retained_bytes_and_unproven_wrappers_consume_capacity; completed_build_cannot_exceed_project_bytes; pre_build_reservation_alone_refuses_before_writing |
| LOW-1 | S21-6b | parent_identity_swap_refused |
| LOW-2 | S21-5b | owner_add_ignores_staging_and_marker_hides_root; git_add_never_stages_staging |
| LOW-3 | S21-6c | marker_failure_and_deadline_retry; mid_build_deadline_and_partial_marker_are_retryable; deadline_retry_alone; retry_finishes_deferred_failed_build_cleanup |
| LOW-4 | S21-8a | bounded_history_serialization_and_full_commit_ids; serialization_stops_at_first_over_limit_chunk |
| LOW-5 | S21-10a | mount_device_refused_and_reported (HM-2a/HM-2b, top and nested folder) |

Tests use the `test_S21_<sub-ID>_` prefix in tests.test_workspace.WorkspaceTests,
except LOW-5 in tests.test_health_workspaces.MountBoundaryTests. Exact names are
in the catalogue and the evidence summary. Existing base assertions are unchanged:
AST comparison of every inherited assert call/statement found zero differences.
New-regression oracle corrections are explicitly recorded in assertions.md.

## Final validation

All commands use PY=~/Code/temp/cocolo-tfvenv/bin/python with -B.
No test modules beyond the four authorized modules ran; metadata inventory only
imports/discovers other modules. No full suite or --affected run was started.

- Required parallel_tests named-module proof: 113 tests, all green;
  metadata_errors [], budget_failures [], every S21 requirement passed.
  tests.test_workspace: 27 tests, 5.313s worker time;
  tests.test_health_workspaces: 79 tests, 3.511s;
  tests.test_lifetime_cap_guard: 7 tests, 0.809s.
  Test phase 5.3s elapsed, 9.633 job-seconds; preflight 8.530s.
- tests.test_codex_preparation: all 31 socket-free tests passed in 8.805s.
  A runtime audit guard prohibited socket operations. Its one explicit socketpair
  scenario was omitted without changing the test; primary must run it with sockets.
- Catalogue regenerated twice, byte-identical. Existing named modules already have
  layer/stage/timing registrations; all seven new sub-IDs are registered through
  tests/requirements/s21.json and generated scripts/test-requirements.json.
- Lifetime caps registered for staging count, retained bytes, and streaming history;
  past-limit tests prove refusal and recovery. git diff --check passed.
- No ruff executable was available; no installation attempted.

[security-round2-green.json](security-round2-green.json) preserves the relevant
runner fields, exact test outcomes, requirement results, red counts and catalogue hash.

## Implementation and integration

`remove_workspace(prepared, stopped=True, owner_journal=driver_journal)` uses the
original LaunchJournal descriptor's lifetime proof, process id and named inode.
No second flock is taken for this in-process authorization. Prepared values are
process-sealed and the on-disk marker must equal the issued bytes. Background
HM-2a/HM-2b still requires a stopped owner and complete live/pending records.

Project staging admission holds an exclusive nonblocking flock on its pinned
container through materialization. It permits at most 8 retained wrappers and
256 MiB measured logical st_size bytes (including directory metadata), plus a
conservative reservation before creating a new wrapper; completion rechecks actual
bytes. Unknown leftovers count. Child edits are measured on the next admission;
this does not replace S28's runtime memory quota. Removal releases capacity.

The staging-local .gitignore is published without replacement (hard link of a
complete temporary file) and never edited: an existing exact '*' file is kept,
anything else refuses with workspace_ignore_conflict (audit A1, AUDA1-R4). New
markers replace the absolute state-root text with a sha256 digest; since audit A1
(AUDA1-R3) write markers are version 2, bound to child id, allocation id, staging
container and wrapper device + inode; version 1 write markers are read but are no
ownership proof (see docs/requirements/audit-a1/REQUIREMENTS.md).
No trusted database record/schema or API op-set changed. New refusal reason
workspace_staging_full is local to workspace admission (no closed reply union).

Pre-marker errors remove the newly created wrapper. Build failures get a separate
bounded cleanup share; unfinished cleanup retains marker and .building proof.
A same-id retry, serialized under the staging flock, cleans only an exactly marked
unfinished build; successful preparations remove .building before returning, so
duplicate completed ids remain refused. Unexpected crashes keep owner proof.
Mount device changes are refused before descent/chmod, with existing failure
findings; no new health reason code. Same-device bind mounts need S28's unmount
protocol, since st_dev cannot distinguish them.

## Primary reruns

1. Review/commit these uncommitted changes. Rerun the three named proof modules on
   Linux and macOS, then the complete tests.test_codex_preparation with sockets
   enabled, especially:
   tests.test_codex_preparation.CodexPreparationTests.test_held_git_export_does_not_block_original_control_loop_and_cancelled_work_stays_charged_until_return.
2. Include tests.test_launch_journal and normal driver integration in the primary's
   broader run, since LaunchJournal gained a process-local ownership predicate.
   Broaden with the normal affected/full workflow only in the primary worktree.
3. After merging, regenerate scripts/test-requirements.json twice and run
   root:test_generate_test_metadata before the primary full run. Release authority
   must refresh runtime VERSION/digests before tests.test_runtime_release; those
   release files are intentionally unchanged here. Run normal repository lint.

No full run is in flight. No owner decision needed. Write-child launch remains S28.

---

## Prior round-1 handoff (preserved)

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

## Known behaviour before S28

One planted symlink or foreign-owned file in `.cocolo/staging` blocks all further
workspace preparation for that project (it fails closed and shows as
`workspace_unavailable`). HM-2b reports it; the owner removes it. Revisit in S28,
where a child writes into the workspace.

## Raw evidence removed (decision 1017)

2 raw evidence file(s) were kept in this folder (2026-11-28 to 2026-12-04): security-round2-green.json, security-round2-red.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
