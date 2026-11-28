# S18 BUILD round 1 handoff

Branch `feat/s18-gate-server`, base `33bf6f073857372ecc86059dfb893b65d7e17407`.
Changes are intentionally **uncommitted**: the user prohibits .git writes.
VERSION remains 0.8.76; no release digest/catalogue was refreshed.
Both installed adapters still advertise only `read-only`; write preparation still
refuses. The new construction APIs do not enable admission of write children.
Choices 9/10/12 are **512-interim**, owner question **512 OPEN**.

## Implementation

- `gate_server.py`: attempt-bound, single-use authority; private exclusive JSONL
  journal; fsync before allow; no authority from a JSON reply without its recorded
  in-process ticket; owner deadlines <=600 seconds; callback/run/record/byte caps;
  fail closed on every failure. A real callback timeout permanently closes the
  attempt and cannot start another callback worker.
- `adapters/claude_gate.py`, `gate_hook.py` (library and isolated entry point):
  synchronous authenticated private Unix hook route, exact replies, errors block.
  Claude tool list excludes shell/web/MCP/spawning, `dontAsk` is the baseline,
  settings sources/session persistence are disabled. A positive gate hook is the
  only intended permission for an edit. Managed settings and hook-death behavior
  must still be proven on the real reviewed client before activation.
- `adapters/codex_gate.py`: owned stdio app-server launch, trusted executable
  resolution in the non-injected path, strict bounded NDJSON and message schemas,
  bound thread/turn/item lifecycle, untrusted approvals, disabled network/web/MCP,
  plain accept/decline only, bounded close/TERM/KILL/reap. No socket/daemon attach
  path. Unknown protocol fields/methods/items stop the attempt. This is a closed
  protocol subset, not a claim that every current client notification is supported.
- `gate_policy.py` stays pure. Three interim choice fields reject other readings.
  Narrow self-approved command reads are recorded as observations, never effects
  authorized after the fact. Unsupported auto-approved command forms stop the run.
- S17c adapter `gate`/`verify_gate_authority` interfaces, attempt-aware
  `registered_gate`, synchronous gate configuration, six RUNTIME_FILES additions,
  requirement and entry-point/test metadata registration.
- No learning/account table, schema, record-shape or global refusal enum changed.
  The new journal is dedicated per-attempt storage, never copied by those APIs.

## Red -> green evidence

`red.txt`: 17 tests, 33 missing-API/subtest errors, 0.015 s before implementation.
`red-hook.txt`, `red-outbound.txt`, `red-protocol.txt`, `red-start.txt` preserve
additional failing boundary tests before their fixes. `targeted-initial.txt`
preserves the two executions of the replaced S17c absence assertion.

| Requirement | Local green test evidence (abbreviated method names) |
|---|---|
| S18-1 | GateServerTests.record_before_allow_single_use_and_attempt_binding; missing_record_failure_forgery_and_expiry; registered_gate_checks_attempt_and_never_trusts_json_allow |
| S18-2 | ClaudeGateTests.matrix_permitted_refused_escalated_command_edit_mcp_network; missing_malformed_disconnected_timeout_and_owner_refusal |
| S18-3 | CodexGateTests.matrix_command_edit_refuse_escalate_mcp_network_and_wire; autoapproved_read_record_and_unapproved_write_completion |
| S18-4 | GateServerTests.silent_approver_actually_times_out_and_closes_authority; journal_fsync_failure_and_silent_recorder_never_publish; CodexGateTests.silent_approver_and_missing_gate_reply_kill_and_reap |
| S18-5 | S18InterimPolicyTests.interim_choices_have_one_closed_config_point_each |
| S18-6 | ClaudeGateTests.synchronous_hook_config_no_shell_and_writes_disabled; hook_entrypoint_isolated_help_and_malformed_input_block; GateServerTests.socket_service_protocol_without_opening_a_socket |
| S18-7 | CodexGateTests.owned_launch_untrusted_no_network_and_bounded_kill; real_pipe_reader_timeout_on_fake_owned_process; untrusted_executable_and_start_failure_close_gate_before_effect |
| S18-8 | CodexGateTests.strict_frames_unknown_fields_binding_and_missing_approval; partial_frames_and_eof; closed_startup_metadata_and_inert_reasoning_are_validated |
| S18-9 | GateServerTests.owner_exact_question_600_seconds_and_explicit_answer; silent_approver_actually_times_out_and_closes_authority |
| S18-10 | CodexGateTests.file_content_binding_and_forbidden_amendments_on_wire; outgoing_rpc_cannot_change_policy_or_send_unreviewed_method |
| S18-11 | S18InterimPolicyTests.autoapproved_read_recognizer_is_narrow; CodexGateTests.autoapproved_read_record_and_unapproved_write_completion; failed_selfapproved_read_is_still_recorded |
| S18-12 | GateServerTests.capacity_private_journal_and_lifetime; CodexGateTests.item_message_and_byte_caps_and_duplicate_requests; existing runtime-file-set test (passed separately) |

The full check names and registry links are in `tests/requirements/s18.json`.
Socket-linked IDs S18-2/4/6/12 remain **not_run** at the complete requirement level;
the table reports only the local checks, not release acceptance.

Final registered run: **161 tests, 9 modules, all green**, `metadata_errors: []`,
`failed_units: []`, `budget_failures: []` (`registered-green.txt`, durable case outcomes in `registered-summary.json`). Worker phase
6.2 s; discovery 2.621 s; preflight 8.763 s. Module seconds: gate server 0.3,
Claude transport 0.6, Codex transport 0.3, policy 0.244, hook config 1.6,
S17c installed 0.7, S17c provider 0.9, metadata generator 6.2, entrypoint 1.7.
The generator test regenerates twice, byte-identically, against the committed-format
catalogue. An earlier registered run exposed component-layer process restrictions
and missing entry-point registration; fixed by the correct scenario classification
and a dedicated isolated hook process check, without weakening assertions.
The existing runtime-file-set test also passed in the earlier 154-test/2.698 s
named-module run. Final `ruff check .` and `git diff --check` pass.
No full suite, actual socket, container, network call, sign-in or provider process
was run. The only native child tests are our hook entry point, standard project
help entry points, metadata generators and a Python pipe stub. No test is in flight.

## Existing assertion change

Exactly one source assertion, run for both providers: absence of callable gate
`False` -> callable gate `True` plus unbound `{'decision': 'deny'}`. The mode and
write-prepare refusal assertions remain. See `assertions.md` for the exact old/new
assertions and reason. No other pre-existing assertion was removed or changed.

## Primary reruns (outside this sandbox)

From the worktree root, with `PY=~/Code/temp/cocolo-tfvenv/bin/python`:

```sh
COCOLO_SKIP_REAL_PODMAN=1 "$PY" -B scripts/parallel_tests.py \
  --module codex:tests.test_gate_server \
  --module codex:tests.test_claude_gate_transport \
  --module codex:tests.test_codex_gate_transport \
  --module codex:tests.test_gate_policy \
  --module codex:tests.test_hook_config \
  --module codex:tests.test_s17c_installed_catalogue \
  --module codex:tests.test_s17c_provider_adapters \
  --module root:test_generate_test_metadata --module root:test_entrypoint_inventory
```

Socket module is authored/registered but **never executed by the builder**:
`tests.test_gate_socket.GateSocketTests.test_live_unix_hook_allow_refuse_and_server_disappearance`
and `test_disconnected_and_silent_hook_close_gate`. Run in a clean environment:

```sh
mkdir -p /private/tmp/s18-primary
chmod 700 /private/tmp/s18-primary
cd packages/codex-agents
env -i PATH=/usr/bin:/bin TMPDIR=/private/tmp/s18-primary \
  COCOLO_SKIP_REAL_PODMAN=1 PYTHONPATH=../../scripts \
  ~/Code/temp/cocolo-tfvenv/bin/python -B -m unittest tests.test_gate_socket
```

Primary owns security review, affected/full runs after editing has stopped, and
later release digest/version integration. The existing current-version digest pin
is deliberately not refreshed and will disagree with this changed runtime until
that release integration. Do not weaken it.

## Owner steps / remaining release blockers

1. Decide question 512 (choices 9/10/12). No broadened interpretation is enabled.
2. With explicit authorization, run the GA-16 matrix through real Claude hooks and
   codex-cli 0.169.0 app-server in the S20/S26/S28 container path. Check filesystem
   sentinels before/after each allow/refusal, kill/failure and silent approver case.
   Validate the closed schema subset against real startup/results/notifications;
   add red tests for any necessary additional protocol shape before extending it.
3. Claude: show hook nonzero/kill/missing executable/disconnection/timeout cannot
   grant edits under dontAsk; prove user/project/managed settings and optional hooks
   cannot widen permission. Missing baseline-denial proof is a release blocker.
4. Codex: prove untrusted requests precede command/edit/MCP effects, real network
   bypass is blocked by sandbox+egress, auto-approved reads are captured as reads,
   and detached/crashed/silent approver paths leave no server/container or effect.
   Keep wire capture proving no acceptForSession or execpolicy amendment was sent.
5. Keep write children disabled until both adapters pass these live/container checks
   and the independent security review accepts the route. Stub evidence is not a
   substitute for the S17b leftovers or full GA-16/PP-3 release compliance.
