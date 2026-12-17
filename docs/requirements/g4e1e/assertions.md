# E1e assertion changes

Existing test assertions remain unchanged. The pre-approved runtime AST pins
in packages/codex-agents/tests/golive_spawn_inventory.json change as follows:

- `codex_agents/container_launch.py`: `046b850702d2c94fe7ffbc0028c0baa33020a91d849db6ae643442878576f389` -> `699ff5b05eacd2f11e0a0667541b590511027c93367dd2ec8a0c7e977776e80f` (E1e requirements 1–4).
- `codex_agents/egress_proxy.py`: `c589195ac559a2e1b8579147a7924710ae36fda62425d6cd701417b1f7288cea` -> `ffee27456ceebf72524e4a851cf722dbaaa82200102d91c0e4d8ab19db62aba2` (E1e requirements 1–4).
- `codex_agents/login_proxy.py`: `f90b646b89de762c900fde368051034449058a19b9ba78d7f74ce1bce6a92c4b` -> `e945667d9a2d5fd1d671e207b968c5eadbded72ebd71a5d9125c68cf43dbade8` (inherited E1d runtime, unchanged in E1e).

The login_proxy digest changes in its module row and three existing spawn rows;
their call expressions stay unchanged. Its pin was stale on the supplied E1d
head. These are whole-module review fences; no process-spawn site was added or
removed. Inventory checks were red before the pin updates. New transport checks
reuse U21C2-R3; catalogue additions register eight new tests. No existing
expectation, lifetime bound, callback capture, retry check or custody check was
weakened. New tests require independent fallback, bounded helper waits and
cross-process same-ID insertion in both destinations.

## Fix round 1 (pre-approved review corrections)

- egress_proxy module AST pin: `ffee27456ceebf72524e4a851cf722dbaaa82200102d91c0e4d8ab19db62aba2` -> `1cc9c16cfbbed3867f3084ae6e43fc1bb8423d952ed5809f27dbc482adf55e69` (requirements 5–7: waiting admission, bounded direct writes, inode reconciliation). No spawn expression changes; no other pin changes in this round.
- Recorder timing bounds: `<.5 s` -> `<2 s` (two assertions), `<.6 s` -> `<2 s`, direct fallback `returned.wait(.6)` -> `returned.wait(2)`, aggregate stalled-handler `<2 s` -> `<4 s` with matching shared join deadline. Requirement 8 explicitly permits scheduler slack; production remains 1 s main + .2 s fallback.
- Dedup contention delay `.1 s` -> `.02 s` in both thread and process tests, retaining overlapping lookup/insert pressure within the fallback budget. Unbounded two-process `waitpid(pid, 0)` -> five-second shared WNOHANG polling deadline, then kill/reap of the exact overdue PID; successful statuses still must be `[0, 0]`.
- Stalled writer injection targets `egress-record-stalled-record` instead of `stalled-record`, because filesystem I/O now runs on the bounded helper; the direct caller catches the expected TimeoutError. All original evidence/custody/dedup assertions remain.

## Fix round 2 (pre-approved confirmation corrections)

- egress_proxy module AST pin: `1cc9c16cfbbed3867f3084ae6e43fc1bb8423d952ed5809f27dbc482adf55e69` -> `4c3f448a9e175e61b794655b0432c96460905863294f6eb47dd0f32c0c321c48` (requirements 9–10: zero-byte failures create no uncertain tail; fstat is inside guaranteed descriptor cleanup). No spawn expression changes or other pin updates. Inventory was red before this update.
- Ordinary burst fsync: real `os.fsync` after `.01 s` delay -> fake successful fsync, retaining all 24 rows, client identities, eight 200s, eight 403s and eight connection-limit rows. Requirement 12 separates admission coverage into the controlled WAITING test; no real-storage throughput claim. No existing assertion or timing bound changes.
- Requirement 11 explicitly narrows the former STATUS durability claim: shared fallback admission can send an ID-less attempt to stderr while an ID-bearing helper waits for the completion flock. The new test holds that real flock until the ID-less attempt has timed out and emitted stderr.
