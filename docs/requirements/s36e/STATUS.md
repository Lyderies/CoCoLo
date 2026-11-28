# S36e G3 goal runner integration - COMPLETE, committed on feat/s36e-goal-runner (base 0fb3f9da)

2026-11-29. Green: GL-13, GL-14, GL-17, GL-22 (with GL-6) and GL-23 whole (nine pending tests, markers and registry
rows removed; assertions untouched: assertions.md). GL-20 and GL-21 stay pending for S36f. Raw red observations
for the nine tests: red-observations.json. My own extra tests (test_s36e_goal_runner, 18 tests, S36E-1..3) were written
together with the code, after the pending tests had given the red.

Where the code is (no provider or model name anywhere; no new runtime module, so runtime_files.py is unchanged):
- `orch_goal_engine.py`: `propose` decides every kind (unit applies; check/step become one `goal_change` owner question;
  question and failure use the engine's own rules; ten refused in one session pause the goal and alert once);
  `tick` (idle heartbeat, a sweep at most every 5 min while busy, a retry time passed); `iterate` commits collected
  results/reattach/loss in their own transaction BEFORE the launch transaction (GL-23: the S36d inherited LOW 9);
  a queued unit already in the launcher's running set is reattached, a queued unit with a waiting result is recorded;
  a native unit gone from the session is re-queued once, then `unit_lost`; coded launch refusal retries 3 times
  (1 h, 2 h, 4 h, durable on the unit row), no code is `silent_refusal`; `message()` is the one digest message (<= 1.5k
  tokens, new results named once); `boundary` hook called at each iteration end with its trigger.
- `runner.py`: `attach_goal`, `goal_session` (digest goes through `held`, the one gate, so pause and hand-off stay quiet),
  `goal_event(kind)`, `goal_step` (called in the loop: proposals, one iteration per event batch, a tick each minute),
  proposals drained under the core's records-folder lock, hand-off waits for the iteration end (soft) or the safe point
  (hard), the digest rides in the resume packet and the fallback preamble, one plain line at a new session.
- Registered: tests/requirements/s36e.json, scripts test-layers/stages/timings, lifetime_caps.json (4 entries),
  scripts/test-requirements.json regenerated twice, byte-identical.

Not in this step (for the primary): `goal.*` commands in commands.jsonl (pause, resume, approve, stop, update) are not
handled by `Runner._perform` yet, and answering a `goal_change` question does not apply the change; the real launcher
and session adapters are wired at IP-E/S36h. Records and shapes: records-upgrade.md.

Runs (all green, COCOLO_SKIP_REAL_PODMAN=1): test_orch_16_goal 35 s, test_s36d_goal_engine 4.4 s, test_s36b_goal_records
28 s, test_s36a_pending, test_s36e_goal_runner, test_s32_runner, _lifetime, _records, test_s32_round2/3/4,
test_s32_runner_socket (sockets worked, 2.4 s), test_lifetime_cap_guard, test_core_api_goal, test_goal_ledger,
root test_generate_test_metadata. Last run: 29.5 s wall, metadata_errors [], budget_failures [], over_budget [], preflight 9.4 s
(validation.log, socket.log, related.log). ruff 0.16.3 clean; git diff --check clean.
