# ONE-EXE integration STATUS (branch one/int from version/0.4.0 37e96d7d)

Merged in order: one/u1b 1c0828a9, one/u2 d2777639, one/u2c a5b3c8e1, one/u4p ef9dc3aa. Conflicts: inproc.py (U1b fix kept; U2's scope_hook/_scope_event and
checked preload(check) added on top of U1b's `_load_lazy_imports`), flow.py (U1b's hand-off marking kept), setup.sh (engine block + 3.14 text),
wizard_direct_driver.py and test_setup_w13_starts.py (U1b side), docs STATUS (both), registries (union, test-requirements regenerated).
Wired: engine serves `session.open {project}` -> {version_case, action, release, installed, [socket, session_id, token], control_project} and
`session.close`; refusals are JSON-RPC errors with data {code, action, control_project}; `control_project` is the reviewed adapter's own report
(terminal_actions.is_control; False without an adapter), never a client value; update.run calls Session.begin_update before the wizard and
finish_update(project) after (done, stopped or rolled back; a refusal is told in the reply summary); the engine closes its session at the end.
Tests: unit session/update/control tests, real-pipes `test_a_second_start_is_one_python_launch_and_session_open_reaches_an_authenticated_core`.
Assertion changed: test_session_open_and_close_are_served_...: reply key set gains `control_project` (requirement changed).
