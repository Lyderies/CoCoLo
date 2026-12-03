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
