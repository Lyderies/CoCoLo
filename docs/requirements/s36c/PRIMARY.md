# Primary handoff

All changes are uncommitted at base 168a7934, per the workspace restriction.
Keep the Phase 6 gate closed until the normal review/full-run process completes.
No tests are in flight. No runner code changed.

The core socket suites cannot be run by this builder. Re-run the following ten
modules from this worktree after reviewing the uncommitted diff (or a separate
checkout once the primary can commit). Existing socket-free subsets were run;
the complete modules below have **not** been claimed green.

```sh
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --jobs 1 \
  --module codex:tests.test_core_api_reads \
  --module codex:tests.test_core_api_events \
  --module codex:tests.test_core_api_talk_control \
  --module codex:tests.test_core_api_transport \
  --module codex:tests.test_core_api_terminal \
  --module codex:tests.test_core_api_hardening \
  --module codex:tests.test_core_api_round3 \
  --module codex:tests.test_core_api_round4 \
  --module codex:tests.test_core_api_round5 \
  --module codex:tests.test_core_api_round6
```

The parallel runner provides short temporary directories and its clean worker
environment. Also include root:test_e2e_core_api in the primary's normal lifecycle
gate when sockets are available. No broad/full test run was started here.

Known primary decision: the round4 exhaustive schema assertion pins the old
owner-only method universe, which excludes all goal methods and cannot represent
orchestrator-only goal.propose. It is left untouched. See assertions.md for the
exact old → proposed assertion and design line references. A static comparison,
without starting a socket, confirms the thirteen added methods in
assertion-verification.txt. No G0 assertions need correction.

S36b/S36e interface contract: G0's goal files are read as documented in the
test_core_api_goal module header. Commands carry full goal method action + params;
the runner consumes/acks them and is the only canonical goal state writer. The
proposal intake exception is capped and is the only goal file the core writes.
The runner must serialize proposal updates with the existing directory flock;
see records-upgrade.md. No runner goal engine or command consumer was built here.

Reproduction of the green builder selection:

```sh
COCOLO_SKIP_REAL_PODMAN=1 ~/Code/temp/cocolo-tfvenv/bin/python -B scripts/parallel_tests.py --jobs 1 \
  --module codex:tests.test_core_api_goal --module codex:tests.test_orch_16_goal \
  --module codex:tests.test_goal_ledger --module codex:tests.test_s36a_pending \
  --module codex:tests.test_lifetime_cap_guard --module codex:tests.test_s32_runner_records \
  --module root:test_generate_test_metadata
```

The registry and catalogue changes remove only the 26 S36c pending rows, add
normal GL coverage metadata, and preserve all other pending ownership. Tests
remained in existing registered modules; the new limit sites are registered in
tests/lifetime_caps.json. Primary must regenerate the catalogue twice and rerun
root:test_generate_test_metadata on any eventual merged head, per builder rules.
