# 110S requirements: setup after an interrupted update

- R110S-1: a hand-over left `prepared` (never entered) by an update does not stop a later update to a different runtime: it is judged against its own runtime, interpreter and snapshot, then fenced; a changed one stays refused.
- R110S-2: a hand-over left `preparing`, `prepared` or `fenced` with a stage from another release, with nothing published, is superseded on its own evidence; same-release retry behaviour is unchanged.
- R110S-3: a real install rehearsal (real setup processes, isolated HOME and project): N-2 -> N-1 -> N, and an update killed after `prepared` or while `preparing` with a stage, then a different-runtime release; every later update completes all steps.
- R110S-4: a release-cut check: runtime-releases.json has no duplicate digest and no version gap.
