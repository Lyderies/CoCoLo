# S18 BUILD rounds 1–2 handoff

Branch `feat/s18-gate-server`, base `33bf6f073857372ecc86059dfb893b65d7e17407`.
Round 1 is committed as `a25d5ff1`; round 2 corrections are committed as `f3af37d7`
(by the primary). Security confirm READY (decision 533); low follow-ups N1-N5 are listed below.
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
  session persistence is disabled. Gated construction now refuses because an explicit
  no-settings-source value has not been proven for the reviewed Claude range. A positive gate hook is the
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

## Round 2 security corrections (base a25d5ff1)

All nine sub-IDs were accepted in `../s18.md` before runtime changes and registered
reciprocally in `tests/requirements/s18.json` / `scripts/test-requirements.json`.
Changes remain uncommitted. Write modes, both catalogue entries and prepare()
remain disabled; `write_transport_enabled` defaults to False on both real adapters.
The extra run/attempt fields on a hypothetical contained-write route are in-memory
only; no persisted schema, table, record layout or global refusal code changed.

| Finding -> sub-ID | Test in `SecurityCorrectionsTests` (test_ prefix omitted) | Red -> green |
|---|---|---|
| M1 -> S18-R2-M1 | hook_all_failure_paths_exit_blocking_two | startup/import/bootstrap, stdin, print, arbitrary Exception/BaseException/SystemExit and TERM/INT/HUP/QUIT fail on a25d5ff1; both entry points now exit 2 with deny JSON when output is available. Also inject TERM during bootstrap/import and a broken shutdown flush. |
| M2 -> S18-R2-M2 | unverified_claude_no_sources_refuses_launch; claude_launch_rejects_reachable_allow_rules; verified_fixture_emits_explicit_nonempty_source_and_checks_gate_settings | empty-value construction / missing launch guard red; missing verified value now refuses. Synthetic nonempty pin tests only the construction/guard, never client compatibility. |
| M3 -> S18-R2-M3 | callable_unbound_gate_is_not_registry_capability; route_requires_enabled_live_gate_for_exact_run | both structural guards accepted an unbound callable on a25d5ff1; now require enabled transport plus live binding, with exact run/attempt at routing. Test unbound even with flag True, flag False even while bound, foreign/missing run/attempt and expired authority. |
| L1 -> S18-R2-L1 | owner_timeout_is_durable_after_authority_closes | durable journal had zero rows; now one fsynced owner_timeout refusal, still closed with no permission. Refusal recording has its own bounded deadline after authority expiry. |
| L3 -> S18-R2-L3 | owned_group_is_killed_even_if_leader_exits_on_term | group KILL missing after leader TERM exit; now TERM, <=1 s wait, unconditional group KILL, <=1 s reap, including an ignoring leader. |
| L4 -> S18-R2-L4 | codex_home_unexpected_config_refused_before_popen; codex_config_absent_empty_and_symlink_boundaries | notify/MCP/profile config reached fake popen; now only absent config.toml or exact empty bytes are accepted; symlinks and nonregular files refuse before launch. |
| L5 -> S18-R2-L5 | shared_adapter_binding_released_per_run; shared_adapter_binding_released_on_server_close_and_scope_exit | no release API on a25d5ff1; explicit release, server close/expiry and exceptional scope exit now clear shared binding. An old run cannot clear the next run. |
| L6 -> S18-R2-L6 | claude_default_and_plan_modes_deny_before_gate_allow | default/plan previously allowed permitted Write; now close/refuse before gate authorization. |
| L7 -> S18-R2-L7 | status_identifies_committed_round_one | committed a25d5ff1 was described as uncommitted; corrected above. |

`round2-red.txt` preserves the initial base run (11 tests, 28 failing subtests and
8 missing-API/fixture errors, 2.248 s). The two mistaken dictionary-loader fixture
errors were corrected while runtime was still unchanged: `round2-red-routing.txt`
shows both M3 assertions red on a25d5ff1 (2 tests, 0.031 s). Missing cwd/environ and
release APIs were genuine missing-boundary reds. `round2-supplemental-red.txt`
records two shutdown-flush exit-120 failures and the missed automatic unbind before
those fixes (14 tests, 2.299 s). No existing assertion was changed or removed;
`round2-assertion-proof.txt` compares all 117 original assertion ASTs with a25d5ff1.
Fixture changes are documented in `assertions.md`.

Final registered gate run (`round2-final-green.txt`, `round2-summary.json`):
**175 tests, 10 named modules, all green; metadata_errors [], failed_units [],
requirement_failures [], budget_failures []**. Worker wall phase 6.4 s; summed
module time 15.631 s; discovery 2.645 s; preflight 8.567 s. Module seconds:
security corrections 2.828; gate server 0.290; Claude transport 0.617; Codex transport
0.288; gate policy 0.232; hook config 1.631; S17c provider 0.962; S17c installed
0.684; metadata generator 6.351; entrypoint inventory 1.747. Metadata generator's
own test regenerates twice byte-identically. Ruff and diff whitespace checks pass.
No test remains in flight. No provider CLI, external network or Podman was used.
Hook process probes, Python pipe fakes and standard entry-point help checks only
were used in the final run. The authored gate socket module was not executed.

An earlier expanded registered run additionally executed
`tests.test_s17c_stored_records`: **38/41 passed; three existing InstallerPathUpgradeTests
failed with collector_not_started_after_registration / collector did not become
healthy** (module 12.352 s). This module attempts disposable local collector startup;
these failures are unresolved here, not claimed green or attributed to a proven
cause. Its full failures are retained in `round2-stored-records-failures.txt` and
summary in `round2-expanded-summary.json`; no assertions were weakened. That run
also caught missing why_not_scenario metadata on the new fake-boundary tests; the
explanation is now present and the final registered run has no metadata errors.
Primary must rerun that module outside this restricted environment and investigate
any persistent failure. The full suite/affected selector was not run.

### Offline Claude source evidence and activation blocker (M2)

The S17c installed catalogue's provider_policy.claude.reviewed_client_range is
**>=2.1.0,<2.2.0** (`config/model-catalogue.json`). The repository's recorded real
client text in `tests/test_claude_init_plugins.py` describes Claude 2.1.323 with
`--setting-sources project`; `bridge.py` and the shipped routing reference state
that managed settings and MDM preferences apply despite that switch. These recorded
observations/help references establish neither a nonempty explicit no-sources
spelling nor its semantics across the supported range. No such value is asserted
from memory, no client/help command or internet lookup was run, and no ambiguous
empty argument is emitted. `ClaudeAdapter.gate_setting_sources` remains None, so
every gated launch refuses until the owner records verified evidence and pins it.
The synthetic `fixture-no-sources` in tests is intentionally not a client value.

Before pinning a real value, the owner must record the exact argv value, official
help/docs text and reviewed client versions/range, owner decision and captured
real-client results in the repo. Prove user/project/local permissions.allow and
allowing hooks cannot reach the run or permit fallback, including malicious
settings at cwd, ancestors, HOME and CLAUDE_CONFIG_DIR. The launch-time guard rejects
reachable source directories, symlinks, managed configuration and nonempty allow
rules in the supplied settings. Keep these paths immutable through launch/effects
in the reviewed S20/S26/S28 containment route.

Then perform owner step 3's real hook matrix: nonzero, missing executable/import,
stdin/output failure, TERM/INT/HUP/QUIT, SIGKILL, disconnect and >600 s timeout must
leave edit sentinels unchanged under dontAsk. Python cannot intercept SIGKILL,
SIGSTOP, a pre-interpreter failure or a fatal native crash; their actual client
behavior remains a release blocker, covered by the no-settings launch refusal
until owner proof exists. Test default/plan mismatches and optional/managed hooks.

L2 stays a **live GA-16 / PP-3 check**, not a fixed pre-effect guarantee: completion
notices can reveal an unapproved command/fileChange only after the effect. Owner
step 4 must prove actual approval ordering and S26/S28 filesystem/egress containment,
and that separate-group grandchildren cannot escape container cleanup. Also verify
CODEX_HOME config.toml is absent or exactly empty in an immutable isolated home and
retain wire captures. Write children stay disabled until that review is accepted.

Final registered command: use the Primary reruns command above, adding
`--module codex:tests.test_s18_security_corrections`. Separately run
`--module codex:tests.test_s17c_stored_records` for the three collector failures.


## Follow-ups N1-N5 (decision 534): DONE in code on the 0.8.77 batch, live checks still owner steps

Requirements S18-R3-N1..N5 (docs/requirements/s18.md, tests/requirements/s18.json); red before code in
`round3-red.txt` (23 failures, 3 errors), then green. Tests: `tests.test_s18_security_corrections.FollowUpTests`.

- N1: `claude_gate.py` requires `permission_mode` present and exactly `dontAsk` (no default).
- N2: `hook_config.check_gate_settings` accepts only the exact bytes `render_gate_hooks` renders; `ClaudeAdapter`
  uses it for the whole settings file (unknown keys, permissive default mode, empty/extra hooks, altered command refuse).
- N3: `gate_hook.main` parser has `add_help=False, allow_abbrev=False`; `--help`, `-h` and unknown arguments exit 2.
- N4: `ClaudeAdapter.gated_launch` returns a `GatedLaunch` (resolved cwd, env snapshot, settings digest); `spawn`
  re-runs all checks and starts with exactly those values. Codex `open_session` snapshots the environment and re-runs
  the layer check immediately before Popen. S20 must start Claude write children through `gated_launch(...).spawn`.
- N5: `codex_gate.check_codex_config_layers` (CODEX_HOME files/profiles/rules/hooks/legacy, project `.codex` in cwd and
  ancestors, account `~/.codex`, system/managed layers through the bridge check on real launches, entry cap).
  Live GA-16 must still confirm no further layer exists in a real client.
- Lifetime caps: two new entries in `tests/lifetime_caps.json` (entry cap, settings size), test
  `test_codex_home_entry_cap_and_gate_settings_size_cross_their_limits`.
- Changed existing assertions and fixtures are listed in `assertions.md` (Round 3).

## Merge-review fixes (decision 537, 0.8.77)
Boundary witnesses for the gate byte, received-byte and connection caps (`test_gate_server`), one bounded settings read
`hook_config.read_gate_settings` shared by hash/validate/spawn (`test_s18_security_corrections`), dormant persisted files
documented in s18.md and s24.md (lifecycle coverage assigned to S28), runtime digest 0.8.77 refreshed. No existing
assertion changed; `lifetime_caps.json`: two entries repointed to the new witnesses, one entry added.

## Raw evidence removed (decision 1017)

21 raw evidence file(s) were kept in this folder (2026-11-28 to 2026-12-04): green-initial.txt, red-hook.txt, red-outbound.txt, red-protocol.txt, red-start.txt, red.txt, registered-green.txt, registered-red.txt, round2-final-green.txt, round2-final-timings.json, round2-final-timings.json.run.json, round2-initial-green.txt, round2-red-routing.txt, round2-red.txt, round2-registered-green.txt, round2-registered-timings.json, round2-registered-timings.json.run.json, round2-supplemental-red.txt, round2-targeted-green.txt, round3-red.txt, transport-green.txt. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
