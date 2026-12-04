# ONE-EXE U3b STATUS (branch one/u3b from one/u3a 820690a, worktree ~/Code/temp/cocolo-term-u3b)

Built: flow.go (engineFolder; pairing by digest + engine release == the folder's VERSION; session.open as the model's dial in engine mode,
token in memory only; gate screens: update offer / check / refusal; startRun with core traffic stopped and a fresh session.open after
every run; first run via tick once the Go prefs are done; chosen providers reach routing (setup.go); reviewed install = install.reviewed
{project} only; session.close + engine shutdown on exit), hooks in model.go / live.go / install.go / main.go.
Engine mode is on when setup.sh sits beside the program (or --engine-folder); --no-engine or no setup.sh keeps the old wizard paths.
Tests: flow_test.go (stand-in engine speaking U2c's session API, recorded testdata/session-cases.json from version_case()), gated
TestFlowRealEngineSession (COCOLO_ENGINE_FOLDER; skips until the engine serves session.open).
Client side of U2c's API (defined, engine wiring pending): session.open {project} -> {version_case, action, release, installed,
[socket, session_id, token]}; refusals are errors with data {code, action}; session.close {}. Updates are not wrapped by the client:
after update.run it calls session.open again (the engine's begin/finish_update, when wired, only need to keep that valid).
ONE-C: the only holder of the token is flow.sess (no String/GoString leak); the one-shot token hand-off file path is not used in engine mode
(each window has its own engine).
