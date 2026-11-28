# S33h status

Implemented, verified and left uncommitted in feat/s33h-settings-read, based on 7be3f724.
No VERSION/catalogue digest change, provider CLI, sockets or .git writes. No background tests remain.

- S33H-READ / TERM-20: requirements.md preceded tests/code. RED.log: five tests fail
  for method_not_found (0.037 s); RED-scopes.log: unchanged exhaustive assertions
  fail for settings.get in all five scopes plus handler-table equality (0.098 s).
  GREEN.log: 20 checks pass, 0.204 s wall (six new settings tests, 12 existing reads,
  two exhaustive scope/handler checks), using real records and in-process dispatch.
- S33H-BOUND: RED-boundaries.log additionally demonstrates a model name escaping
  and a potentially blocking FIFO. Green uses regular, nonblocking, no-follow reads
  inside the pinned goal directory; field bounds and a fake monotonic deadline are tested.
  Success changes no record bytes; unknown is explicit; health settings are not available yet.
- RUNNER-settings.log: six registered tests pass, 0.2 s, metadata_errors [],
  failed_units [], budget_failures []. Module is registered in all three registries;
  IDs come from tests/requirements/s33h.json. The first combined runner hit the
  framework's unit-test sleep prohibition; the deadline test now advances a fake
  monotonic clock, with its assertions preserved. Root metadata tests passed in
  that combined run (five checks, 6.898 s; METADATA-tests.log).
- Requirements generated twice, byte-identical: catalogue-first/second.sha256
  both 4b9b6970eb4293291a1f81f74ebca53c1098cfde42a0314024c4f6d9d97dacc5.
  Ruff and diff whitespace checks pass. IMPORT-ASSERTIONS.log proves a fresh core
  import makes no persistence/socket/process calls and all original round4 assertion
  ASTs remain identical. Existing assertion expressions changed/removed: **zero**.
  assertions.md lists READS/CALLS old -> old + settings.get (decisions 568/621).

Reproduce from this root with PY=~/Code/temp/cocolo-tfvenv/bin/python:
`COCOLO_SKIP_REAL_PODMAN=1 $PY -B docs/requirements/s33h/check_inprocess.py`
and `COCOLO_SKIP_REAL_PODMAN=1 $PY -B scripts/parallel_tests.py --module codex:tests.test_s33h_settings`.

Primary native socket handoff: socket-tests.txt lists 18 cases (12 core reads and
six CoverageRound4 cases). None opened a socket here; 14 were also exercised with
the guarded in-process adapter. Outside this sandbox, from packages/codex-agents:
`COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts $PY -B -m unittest tests.test_core_api_reads tests.test_core_api_round4.CoverageRound4`.
Terminal native handoff: ../cocolo-terminal-s33h/docs/s33h/socket-tests.txt (84 names).

Terminal capture: the S33h settings cases are freshly captured from this exact core.
The newer terminal's earlier non-settings report contracts remain intact: this goal-core
base lacks some of their F2/F3 diagnostic fields. The scoped fixture provenance and
full fresh capture are in terminal docs/s33h; no unrelated contract was downgraded.
