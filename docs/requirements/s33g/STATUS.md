# S33g round 2 — fixes ready for review; wizard validation blocked by sandbox

Work remains uncommitted in the two authorized worktrees. VERSION and release digest records
are unchanged (decision 621). No real provider CLI, terminal launcher, network, socket,
installer, live service or .git write was used. Test subprocesses were trusted Python, git
and explicit fakes only; Go's host-tool shim recorded no attempts.

## Requirement -> red -> green
Requirements/sub-IDs were added to requirements.md and tests/requirements/s33g.json before
regressions and implementation; registry entries are in scripts/test-requirements.json.
- S33G-H1: recorded healthy subscription stream failed before the fix (RED-round2.log).
  DiagnosticLedger now parses observations into memory using the existing provider parser;
  it never writes billing/admission evidence. The healthy stream passes; rejection and
  paid/overage events still abort. The frozen JSON fixture uses the established FAVOURABLE
  subscription event shape; no live client was invoked to make it.
- S33G-M1: invalid result schema formerly reported failed containment. It now names Result
  schema and leaves containment unknown until the enforced probe proves it; an actual marker
  change still fails containment. The frame/schema independence guard is also green.
- S33G-M2: missing bound-record reader was red; the owner path writes a 0600 atomic record
  in an owned 0700 directory, refusing a symlink directory before a client runs. It stores
  version, SHA-256 of the resolved client executable, catalogue revision and checked_at.
  clients.get reads through bounded no-follow directory/file descriptors, checks owner,
  exact modes, regular-file type and link count, and flags invalid record_integrity.
  Each read hashes the current trusted executable without running it; a changed binary,
  missing identity/date or changed catalogue yields "not checked for this version", never
  the previous Safe. Invalid mode, symlink, hardlink, malformed and oversized records have
  additional green handler-level guards. Core read calls never invoke version/model probes.
- S33G-M3: explicit advisory containment can return ready/exit 0 when launch, result, frames
  and reviewed range pass; safe remains false. Wording is "containment not proven yet" and
  explains the reviewed range. Missing containment is not treated as an advisory declaration.
- S33G-M4: wizard client-ranges escaped the fakes (RED-round2-setup.log). Both direct and
  shell harnesses now route it through FAKE_CLIENT_DIRS. The fake tool guards every resolved
  executable against those directories; the unit regression intentionally resolves an
  escaped executable and proves that the guard stops it. The unit test reads harness AST
  without importing its subprocess-based machine preflight.
- S33G-L1/L2: a range confined to one open-ended patch line has no finite top; >=2.1.0,<2.2.0
  no longer warns on every turn/version. Multi-minor ranges retain the preceding-minor edge
  warning (0.169.x <0.170.0). Unsupported/prerelease versions require a COCOLO patch.
- S33G-L4: every resolver excludes the project cwd; shared diagnostics use a neutral
  workspace facade, retaining the existing production private-workspace boundary.
- S33G-L5: invalid deadlines return fixed JSON/error status before probes or writes.
- Terminal TERM15-M2/L3: date/fingerprint display and details toggle were red first;
  F4 shows last owner run <UTC date>, executable fingerprint and stale/integrity reasons.
  Clients remain visible; install Lines appear only once with details open.

## Validation
- GREEN-round2.log / METADATA-round2.log: final 23 check-client tests, 3 root setup tests and
  5 metadata-generator tests pass; runner 6.4 s; metadata_errors [], requirement_failures [],
  failed_units []. No new modules; all new requirement IDs/checks registered.
- REGRESSION-round2.log: 86 S17c catalogue/adapters and S32/S36b record/archive tests pass,
  27.854 s, with subprocess.Popen and socket.socket forbidden.
- INPROCESS-round2.log: 14 affected read/scope/handler API tests pass, 0.122 s, sockets forbidden.
- GOAL-INPROCESS-round2.log: all 46 core-API goal tests pass, 0.760 s, processes/sockets forbidden.
- Terminal GREEN-round2.log: go test ./... with 83 native socket tests excluded, 135 selected
  tests, 4.381 s; host-tool shim attempts []. GOCACHE/GOTMPDIR stayed in .gocache, network off.
- REQUIREMENTS-round2.log: generated twice and compared byte-identically using cmp.
- Ruff and both git diff --check pass. Existing assertion expressions are unchanged.
  The terminal's existing F4 test fixture now populates Clients rather than install Lines;
  its comparisons are identical. See assertions.md and ASSERTIONS-round2.log.

## Wizard limitation and acceptance still needed
RUNNER-round2.log records attempts at all 13 test_setup_wizard_direct modules (base, b–m).
They are blocked at fixture creation by workspace-write: PermissionError writing
~/.cache/agent-orch-tests/run-*. No test fixture was moved into a falsely
trusted location, no location check was bypassed, and no write outside the allowed roots
was requested. The initial root-unit import/process failure in that combined attempt was
fixed; the final metadata/unit run is green. Wizard modules must be rerun with their normal
fixture directory writable, using the durable PY and COCOLO_SKIP_REAL_PODMAN=1:
`$PY -B scripts/parallel_tests.py --module root:test_setup_wizard_direct --module root:test_setup_wizard_direct_b --module root:test_setup_wizard_direct_c --module root:test_setup_wizard_direct_d --module root:test_setup_wizard_direct_e --module root:test_setup_wizard_direct_f --module root:test_setup_wizard_direct_g --module root:test_setup_wizard_direct_h --module root:test_setup_wizard_direct_i --module root:test_setup_wizard_direct_j --module root:test_setup_wizard_direct_k --module root:test_setup_wizard_direct_l --module root:test_setup_wizard_direct_m`

The record is informational: NOTHING gates admission, dispatch, setup, routing or range
widening on it yet. File ownership/modes do not authenticate against another process with
the owner's uid; a same-uid orchestrator can forge owner-only evidence. This limit remains
explicit; no MAC or stronger owner identity is claimed. Archive restore preserves the bytes,
but read-time identity and permission checks still apply. The product's only diagnostic
record producer remains the owner-terminal check-client path. Optional trial remains off.

Primary: native socket regressions remain listed in socket-tests.txt (package, 315 cases)
and terminal docs/s33g/socket-tests.txt (83). OWNER ONLY after review/install: run
`python3 -I -B -S -X pycache_prefix=/dev/null /PROJECT/.codex/orchestration/cli.py check-client --records /PROJECT/.orch/records --deadline-ms 60000`
from the owner terminal; record versions, fingerprints, date, check outcomes, exit status and
F4 projection, and verify no .codex/__pycache__. That live acceptance was NOT run here.
No background test remains running.

## Raw evidence removed (decision 1017)

29 raw evidence file(s) were kept in this folder (2026-11-29 to 2026-12-04): ASSERTIONS-round2.log, GOAL-INPROCESS-round2.log, GREEN-conformance.log, GREEN-final.log, GREEN-initial.log, GREEN-probe.log, GREEN-round2.log, GREEN-setup.log, GUARD-round2-frames.log, INPROCESS-round2.log, LINT.log, METADATA-round2.log, PROBE.log, RED-client-change.log, RED-conformance.log, RED-round2-integrity.log, RED-round2-setup.log, RED-round2.log, RED-scratch.log, RED-setup.log, RED-terminal-frame.log, RED.log, REGRESSION-round2.log, REGRESSION.log, REQUIREMENTS-round2.log, RUNNER-final.log, RUNNER-round2.log, RUNNER.log, RUNTIME.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
