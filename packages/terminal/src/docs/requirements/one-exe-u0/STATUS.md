# ONE-EXE U0: one Go terminal head

Branch `term/one-head` in worktree ~/Code/temp/cocolo-term-one. The Go terminal is its own repo (formerly
cocolo-terminal-proto; the package repo holds only packages/terminal/catalogue.json), so the head is a branch of that repo.
Merge only; no behaviour change; no existing assertion changed.

## Lineage found (repo history)
Linear chain: S33a fix/s33a-r4 4e9250e -> S33b 92804eb -> S33c ce13e15 -> S33e f49276f -> S33f 8ab9928 -> S36g 8d340b1 -> S33h 37bdee7.
Side branches: S33d feat/s33d-launcher d014d01 (off 4e9250e), S33g feat/s33g-client-range b86dfc0 (off f49276f).
Base used: S33h 37bdee7 (contains S33a, b, c, e, f, S36g). Merged: S33d (clean), S33g (2 conflicts).
Not merged: goal-g0-tests c0c71fd (red GL-25 stub tests; S36g f4b4805 states they were brought over), t1-live-data and
t5-setup (ancestors of the chain), master (prototype baseline), goal-g0-tests only.

## Conflict resolutions (S33g merge)
1. round2_test.go TestRound2FakeCoreContract switch: both sides added a case (settings.get from S33h, clients.get from S33g);
   both kept.
2. testdata/core-replies.json: S33h added settings.get variants, S33g added a clients.get variant at the same spot; both
   entries kept (comma joined), file parses as JSON.

## Proof
go build ./... and go test ./... (GOPROXY=off, module cache only, no fetch needed): ok 9.7 s.
Note: with TMPDIR=/tmp/... TestPickerRenderAndSelect fails (expects a /var/ temp path; environment, not the merge); default TMPDIR is green.
Python (package repo b7deafd9, from repo root): tests.test_s33d_terminal_release + tests.test_s33e_wizard (terminal_release and
terminal_launch_cleanup are covered there; no module of that name exists), COCOLO_SKIP_REAL_PODMAN=1, short TMPDIR: 33 tests OK, 0.2 s.
