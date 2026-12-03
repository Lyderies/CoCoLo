# ONE-EXE U2c STATUS (branch one/u2c from one/u1b 29441848, worktree ~/Code/temp/cocolo-one-u2c)

Built: scripts/setup_wizard/session.py (`Session`: open, close, begin_update, finish_update; `version_case`, `runtime_digest`,
`hello`), tests/test_session_core.py (8 tests, real core services on a short temp folder, ~11 s), requirements
tests/requirements/one-exe-u2c.json (ONE-13, ONE-13a, ONE-13b, ONE-14), docs/requirements/one-exe-u2c.md, registered in test-layers,
test-stages, test-timings, test-requirements (regenerated).
Core start: detached `core_api.py` of THIS clone (never the project's copy), records `<project>/.orch/records`, socket
`<project>/.codex/orchestration/core.sock`; readiness = `initialize` answered within 10 s; lease `<records>/core.lease`.
Tokens: owner scope, label `terminal-session:<id>:<engine pid>:<start hash>`; only the hash is stored (ONE-C); nothing logs it.
Default minter is the core's `mint_token` (owner-terminal check); the tests pass the storage step because they have no terminal.
Version cases: equal (+ runtime byte check), older (update offer), newer (refuse, named download), missing/malformed/unreadable/
differs (refuse, plain action). Symlinked or non-file manifest = malformed.
Red: new module, so the tests fail by import before session.py existed; a first run caught two real bugs (the stale-wait counted an
unreaped child as alive; fixed with waitpid) before green.
NOT wired yet: the engine's `session.open` / `session.close` methods and the update lifecycle calls (`begin_update` before update.run,
`finish_update` after) belong in scripts/setup_wizard/engine.py, which U2 owns (branch one/u2); wire them after U2 merges (a few lines:
dispatch `session.open {project}` -> Session.open, `session.close`, and call begin/finish_update around `update.run`).
Limits: the core stays running after a window closes (shared per project); a second engine for the same project reuses the core
through its own lease check; `ps` is used for process identity (macOS, Linux).

## Fix round 1 (Codex review REJECT: H1, H2, M3, M4, M5), all five verified against the code and fixed, red first
- H1: `hello(..., verify=)` checks the CONNECTED socket's peer (lease + sampled process + exact argv) before sending anything; reply must be
  JSON-RPC id 1 with a result/error object; protocol must equal 1.0; readiness requires peer == child.pid before the lease is written.
- H2: `ProcessHandle` (Linux pidfd; macOS kqueue exit watch, checked right before the signal) is opened BEFORE the identity re-check and is the
  only way the outdated core is signalled; no handle -> Refusal `core_replace_manual` (core left alone). Identity = exact argv list + kernel start
  identifier (Linux /proc, macOS sysctl with microseconds; `ps` fallback only on other systems, LC_ALL=C, checked status). Residual: on macOS the
  kqueue check and kill are two calls (microseconds, pid reuse needs a full wrap); documented, never SIGKILL.
- M3: scripts/attest.py `_unexpected_entry` allows exactly top-level `core.sock` when it is a socket owned by this user with no group/other bits.
  Test: real installed runtime open -> reopen -> second session, verifier not mocked (tests/test_session_core.py FixRoundTests).
- M4: `process_info` returns ProcInfo / ABSENT / UNKNOWN; the sweep revokes only ABSENT or a different start; the session refuses to open when its own
  generation is unknown (`session_unidentified`).
- M5: lease (schema 2) records python, script, exact argv, records, socket, project; the match validates that recorded launch, not the current clone;
  test replaces a core started from "download A" from the real clone.
- Existing assertions changed: none (test setUp now stores the check_project_runtime patch as `self.attest_patch`; SessionBase holds setUp/helpers,
  SessionTests keeps all 8 tests and assertions unchanged).
- Tests: tests.test_session_core (19), tests.test_attest (131) green; ruff clean; metadata_errors []. `--affected` not run (attest.py is widely imported).
