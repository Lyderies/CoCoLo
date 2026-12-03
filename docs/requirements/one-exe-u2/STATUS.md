# ONE-EXE U2 STATUS (branch one/u2 from one/u1b b37fa137, worktree ~/Code/temp/cocolo-one-u2)

Built: scripts/setup_wizard/engine.py (Channel = bounded writer + line reader on fds 3/4; Engine = states, cooperative pump, run-scoped
single-use question ids with plan digest, never-retried mutating ids, runs, install.reviewed via terminal_actions.dispatch; JsonTerminal
= second Terminal class; EngineWizard); `setup.sh --engine` (fds 3/4 must be pipes) -> `setup-wizard.py --engine`; inproc.preload (ONE-6
source preload at initialize); Terminal._idle / handover / confirms_preview hooks; flow.py: preview question always asked in the engine,
attest hand-off inside `t.handover`, providers_chosen for setup.run's reply.
Tests: tests/test_engine_session.py (4 real-pipes engine tests, 6 unit tests); registered (layers, stages, timings, requirements
tests/requirements/one-exe-u2.json, docs/requirements/one-exe-u2.md, scripts/test-requirements.json regenerated twice byte-identical).
Green: test_engine_session 10 tests ~10 s. Red proof: with engine.py and the flow/setup.sh edits stashed, all seven tried tests error.
Not in U2: session.open and version cases (U2c: ONE-13/13a/13b), Go client (U3a). protected-scope live flag in `run.state` is reported at state
changes only. A long in-process call or a spinner-less helper child is not pumped (documented in engine.py).
Assertions changed: none (docs/requirements/one-exe-u2/assertions.md).

## Fix round 1 (Codex review: 4 HIGH, 3 MED)
H1 timer-driven pump on every path (Engine.servicing, 0.25 s, no re-entry, off in hand-over) + writer backpressure keeps reading;
H2/H3 Channel.lose defers inside a protected scope (latches SIGTERM; Stop after the scope) and inside Engine.hold (final proof, cleanup);
H4 update.run asks the digest-bound preview question too (flow.ask: preview before the update shortcut);
M5 inproc.scope_hook -> run.state {scope, event, protected, outcome}, reply `protected` + summary line; M6 handover cleanup covers the
whole transition; M7 initialize deadline is absolute through preload checkpoints; follow-ups: malformed error envelope, line cap 1 MiB.
Tests: 7 new unit tests + the update preview in the real-pipes test; 17 tests green.

Fix round 2 (last): H1 the writer's overflow wait now calls the engine pump (dispatch, not only buffering; nested replies may exceed the queue limit up to 2x);
NEW HIGH the pending question carries its validator from creation (send_request validate=), preview questions without a validator are refused (ask raises, answer rejects 'invalid'), flow's preview loop asks again on any index outside 0..3. No existing assertion changed or removed; two tests added.
