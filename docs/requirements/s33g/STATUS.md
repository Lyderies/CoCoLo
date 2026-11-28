# S33g T7 — ready for primary review, uncommitted

Authority: PLAN-0.4.0-v2.md S33g (TERM-15) and release-scope paragraph; terminal TERM-15;
PLAN-0.4.0.md client-upgrade help. Requirements were recorded in requirements.md before tests/code.
Work stayed in cocolo-s33g-pkg and cocolo-terminal-s33g. No provider CLI, network/socket,
real terminal, installer, running service, live project or .git write occurred.

## Delivered
- S33G-RANGE: installed catalogue supplies providers, labels and ranges; numeric outside/top/unknown
  states, with plain patch/upgrade warnings. No provider switch or named-provider policy in shared checks.
- S33G-CHECK: `O/cli.py check-client` (actual orchestration/cli.py) calls installed adapter diagnostics;
  production read-only launch argv, result contract and frame fences, bounded version/output/model checks,
  stable executable digest before/after launch, host-private scratch cleanup, API-key/managed-config refusals.
  Every check reports passed/failed/unknown; a missing terminal frame cannot pass. Results contain fixed
  prose, no exception text, credentials, client path, prompt, model answer or billing data.
- S33G-READ: read-scoped `clients.get` reads client-check.json, re-evaluates current catalogue ranges,
  reconstructs check states without trusting stored prose/safe, invalidates passes on catalogue revision
  change, and never launches a client. Owner writes atomically; archive backup/restore retains exact bytes.
- S33G-SETUP: setup's `attest.py client-ranges` performs trusted bounded version diagnostics only;
  the wizard displays outside/top/unknown warnings. Tests replace every external boundary.
- S33G-OWNER: controlling owner terminal required before live checks. Optional one-version trial is
  deferred because the authority says optionally; owner-only, off by default, no trial flag or bypass.
  Widening ranges remains a patch release. Existing ranges and admission behavior are unchanged.
- CONTRIBUTING.md requires runtime changes to have a new version: package 0.8.78, appended digest
  12cca3f2b092814cf4bd4bac1d343e391424c1bd362105f1d72d5774e19ea991. 0.8.77 entry preserved.

## Red -> green evidence
- RED.log: all six initial package tests fail (missing module); GREEN-probe.log: 9 tests, 0.355 s.
- RED-setup.log -> GREEN-setup.log: missing wizard hook -> 2 green fake tests.
- RED-scratch.log -> GREEN-probe.log: private-scratch call required before model execution.
- RED-terminal-frame.log -> GREEN-probe.log: nonterminal-only frame stream rejected.
- RED-client-change.log -> GREEN-final.log: changed executable refused BEFORE fake model launch.
- RED-conformance.log -> GREEN-conformance.log: required clients.get added to exhaustive scope/method
  fixtures; all 14 affected existing core read/scope cases pass in 0.116 s with socket creation blocked.
- GREEN-final.log: 15 tests (12 new package + 3 runtime-release checks), 0.108 s. RUNTIME.log records
  the preceding runtime-version guard failure, resolved by the required 0.8.78 bump/digest, not an assertion edit.
- RUNNER-final.log: 73 tests (12 codex, 61 root), 6.5 s runner execution; metadata_errors [],
  requirement_failures [], failed_units []. Includes setup steps and metadata generator; global unmeasured
  budget debt / unchecked requirements are the runner's unrelated narrow-run inventory, not claimed covered.
- REGRESSION.log: 86 tests, 27.267 s: S17c provider/catalogue and S32/S36b archive/record modules,
  with subprocess.Popen and socket.socket forbidden by check_regression.py.
- Both new modules and all five IDs registered. Catalogue generated twice byte-identically;
  catalogue-first/second.sha256: 6bb437a66766e3cceb5df99194305f74542d75084a8e15927649a6345481df29.
- Ruff and both worktree diff checks pass. No existing assertion expression or snapshot changed;
  conformance fixture additions are explicitly documented old -> new in assertions.md.

## Primary / OWNER acceptance (not performed by builder)
1. Native core API regressions: socket-tests.txt lists 315 native API cases reserved here (some are also
   checked through the in-process adapter). Run affected API modules with the durable PY,
   COCOLO_SKIP_REAL_PODMAN=1 and short TMPDIR; do not overlap a full run. Terminal reserves 83 cases
   in docs/s33g/socket-tests.txt; use its docs/s33c/check_go.py --sockets, then --sockets --race.
2. Independent security review before release (CONTRIBUTING.md); review the diagnostic owner boundary,
   production fence reuse and fail-closed safety status. No release/install/push was performed.
3. OWNER ONLY, after review/install from the verified package, from the project's owner terminal:
   `python3 -I -B -S -X pycache_prefix=/dev/null /PROJECT/.codex/orchestration/cli.py check-client --records /PROJECT/.orch/records --deadline-ms 60000`
   Record exact client versions, per-check outcomes, exit status and F4 projection; then
   `find /PROJECT/.codex -name __pycache__` must be empty. This is a real provider/model run and was NOT run here.
4. Current built-in Codex bridge declares read containment advisory. Its containment check therefore remains
   UNKNOWN and cannot say safe; Claude can pass only its existing enforced read-only fence. This unit does
   not claim a new OS containment proof. Containment unknowns and any failures require owner investigation,
   not a range override. Results are explicitly the last recorded owner run, not fresh login/version evidence.
5. Range widening and any optional unreviewed-version trial remain separate owner actions; trial stays disabled.

No background check remains in flight. Both worktrees are intentionally uncommitted.
