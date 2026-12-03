# ONE-EXE U4 STATUS (package repo branch one/u4p from one/u2 d2777639; terminal repo branch one/u4 from one/u3b 8808fbb)

Package repo: scripts/build_download_layout.py, tests/test_download_layout.py (2 tests), README "Getting started" and docs/getting-started.md
(one download, run `cocolo`, first run / newer download / normal start / damaged record / mixed-up download, setup.sh fallback).
Terminal repo: e2e_test.go (real `cocolo` binary in a pty via script(1)): catalogue mismatch refusal with no engine started; engine killed mid-run
-> "Some changes may have completed" and the screen restored; only engine_client.go names bash/setup.sh/python; gated real-engine case
(COCOLO_ENGINE_FOLDER) reaching the session step. Not covered, noted: first run to authenticated Home and the "second start = exactly 1 Python
launch" count need the engine's session.open wiring (after U2 merges); the passphrase hand-off on a real pty needs attest on a real account.
