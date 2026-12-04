# ONE-EXE U3a STATUS (branch one/u3a from term/one-head 6d920db, worktree ~/Code/temp/cocolo-term-u3a)

Built: engine_client.go (engineCommand = the only place naming bash/setup.sh; StartEngine; one reader goroutine dispatching by id/method;
one writer goroutine behind a 64-message queue with a 10 s write stall = engine lost; states; one mutating run; initialize 10 s;
questions single use; Answer never sends for a stale/duplicate/unknown id; Cancel = SIGTERM; handoverCommand = tea.ExecCommand that
replies after the release and ends on tty.done or engine exit; CrashText = ONE-10 wording), engine_screen.go (ui.* viewer: step, body,
list, progress, menu/ask_text/toggles/view_text/pause; sanitises again; cancel text "Finishing the current change, then stopping";
kept step log: 0600 file in a 0700 folder, last 5), model.go hooks (view "engine").
Tests (engine_test.go): fake engine (this binary re-executed on fds 3/4), fixture replay of a real engine session
(testdata/engine-fixture.jsonl, recorded from U2 e9ceb659 by driving its real-pipes test), screens, hand-over, deadlines, bounded writer,
death mid-run, kept logs, and TestEngineRealEngineHandshakeAndCancel (runs only with COCOLO_ENGINE_FOLDER=<CoCoLo folder>).
Not in U3a: the flows that start runs, pairing/versions, session token use (U3b), the wizard ExecProcess paths are unchanged until U3b.
Run: GOPROXY=off go test ./...  (and -race -run Engine).

## Fix round 1 (Codex REJECT, all verified red first, now green; GOPROXY=off go test ./... and -race pass)
H1 Close idempotent, later sends refused, writer and pump joined, request pipe closed, reply pipe closed after the drain.
H2 transport failure = engLost: request pipe closed, SIGTERM once, replies drained, reaped after the engine's own cleanup.
H3 per-hand-over completion created when the engine asks; the command waits on it plus a permanent `gone` broadcast; no draining.
H4 reader never blocks: ordered events go to an unbounded spool (pump goroutine feeds the UI); lifecycle signalling is separate.
H5 answers bind to the one current question of the current run; cancel, replacement, completion, close invalidate it.
M6 4096-char limit enforced locally; an answered question stays on screen (sent) and returns on an `invalid` rejection (Reopen).
M7 engine_pty_test.go: tea.Program on a real pty (cooked while released, raw after; completion, cancellation, engine death, Ctrl+C).
Follow-ups: nil params -> {}; fixture replay compares the client's own outbound answers with the recorded accepted ones.
Test setup changes (no assertion removed or weakened; the old outq loop became a stronger exact comparison): client literals ->
newTestClient; c.open[q]=true -> offer(c, q) (the question is now offered through dispatch); close(c.events) -> go c.finish(nil).
