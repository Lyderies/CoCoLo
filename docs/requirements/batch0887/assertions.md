# Assertion changes (batch 0.8.87 seams)

Nothing removed; no credential/endpoint check or negative control weakened. All in
packages/codex-agents/tests/test_s1_child_launch.py unless named.

## A1 (A2M1-1 x A2M2-1): `cocolo_leaks` allows the child-session marker only where A2M2-1 sets it
- old: `cocolo_leaks(environment)`: any COCOLO_* name (any case) other than MARKERS, or the synthetic token's value
  anywhere, is a leak.
- new: `cocolo_leaks(environment, child_session=False)`: the same, except that `COCOLO_CHILD_SESSION` with the exact
  value `1` is not a leak on a row A2M2-1 marks (codex, model, path in restricted/bridge/container/gate/billing). The
  sweep passes `child_session` only for those rows; the production-builder test passes nothing (runner, runner
  version, Claude gate stay strict).
- why: A2M2-1 (accepted, decision 1047) sets this marker after the A2M1-1 filter; A2M1-1 keeps only listed markers that
  grant nothing, each with a written reason, and this one grants nothing (its only effect is a refusal). Reason added to
  docs/requirements/a2m1/REQUIREMENTS.md and batch0887/REQUIREMENTS.md (seam S2).

## A2 (A2M2-1 (b)): the sweep's (codex, model, gate) caller carries an isolated CODEX_HOME
- old: every sweep caller = {HOME, PATH, credentials, markers}.
- new: the gate-path caller also has `CODEX_HOME=/fixture/isolated-codex-home` (input only; assertions unchanged).
- why: A2M2-1 (b) refuses a Codex app-server model child on the gate path without an isolated absolute CODEX_HOME,
  so the sweep errored before reaching the environment check; every real gate caller passes one.

## A3 (A2M1-1 x A4R-1): the disabled-filter negative control
- old: with `without_cocolo_variables` patched to a plain copy, every production row leaks.
- new: with that filter AND `runner_transport.child_environment` (the A4R-1 allowlist) patched to plain copies, every
  production row leaks (same assertion); plus, with only the filter disabled, the rows are exactly
  {codex runner: clean, claude runner: clean, codex runner-version: leaks, claude gate: leaks}.
- why: since A4-R the runner rows pass two independent barriers, so disabling one no longer exposes them; the control
  must disable both to prove the check can see a leak, and the added assertion pins the defence in depth.

## A4 (new negative controls, additive)
- `COCOLO_CHILD_SESSION` reintroduced with value `2` is caught on every row; with value `1` it is caught on every row
  A2M2-1 does not mark (2*3*7-5 = 37 rows, each leaking exactly that name).

## A5 (S26 x S19b): tests/test_container_machine_wiring.py `MachineLaunchCase` fixture config
- old: `ContainerLaunchConfig(image, seccomp_profile, grace_seconds=1)`.
- new: the same plus `workspace_base=str(self.base)` (configuration only; no assertion changed).
- why: S26's launcher checks run workspaces against the config's base, else the host scratch base; the fixture's run
  folder is in the machine's base, so the host-dependent default (None in the S26 builder sandbox, the per-user cache
  folder natively) made 9 tests error natively.

# Round 2 (brief-r2.md; affected run on 1263498a, 11 failed units)

## A6 (S26 S20-6 admission x C3): tests/test_hold_lifecycle.py `ContainerRunHoldTests` fixture
- old: `ContainerLaunchConfig(image, seccomp_profile, grace_seconds=1)`, no run-network engine.
- new: the same plus `login_names=(('codex', 'reader'),)`, and the fake run-network engine wired exactly as the S26
  C4 fixture (tests/test_container_recovery.py, decision 996). Fixture input only; no assertion changed.
- why: S26 (S20-6, MED-1) refuses a contained dispatch at admission without the selected CoCoLo login
  (`cocolo_login_unavailable`, before any slot); a production S26 launcher always selects one and always prepares the
  run's network. S26 fix round 2 gave its own C4 fixture both; this C3 fixture had neither (logs 69, 211).

## A7 (S26 MED-2 x RS-B-B4): recovery entries name their container
- tests/test_account_settlement_driver.py `test_B4_4_the_container_recovery_writes_its_journal_only_after_the_settlement_returned`
  and tests/test_account_settlement_recovery.py `test_r1_M2_the_container_recovery_writes_no_journal_while_the_workspace_remains`.
- old: entry `{'token', 'bridge_run_id', 'workspace'}`.
- new: the same plus `'container_name': 'cocolo-run-' + '1' * 32`. Both assertions (return value, call order) unchanged.
- why: S26 MED-2 (accepted, e65732e8) recovers the gone container's login writer (`recover_login(entry['container_name'])`)
  before settling; every recorded container entry carries `container_name` (launch_journal `_CONTAINER_FIELDS`,
  validated by `_CONTAINER_NAME`). The minimal entry raised KeyError, which the recovery treats as "ask again later",
  so it never settled. The order required by RS-B-B4 (settle, workspace, journal) is right and kept; the product is
  right on both sides (A4-D did not touch container_recovery.py).

## A8 (A3X4-1): tests/test_b2_service_outcome_round2.py `AlteredRowStatusTests.test_an_altered_terminal_delivery`
- old: `status=({}, 0, [])` (the status skipped a run whose own delivery no longer verifies).
- new: `status=({'binding_unreadable': 1}, 0, [])`.
- why: A3X4-1 (a2a3-followups/REQUIREMENTS.md) deliberately changes this: `recording_status` counts a context whose
  lease binding cannot be read under `unrecordable["binding_unreadable"]` instead of hiding it. Every other assertion
  in the case (exact refusal reason on both entries, nothing written, the sweep's `{reason: 1}`, one integrity note)
  is kept verbatim.

## A9 (S26 x TF layers, log 688): no assertion changed
- tests/real_probe.py `process_free_worker()` (new helper); tests/test_container_runtime.py and tests/test_run_network.py
  skip their import-time real-podman probe in a unit/component worker (reason "a component test worker starts no
  process"), exactly as with COCOLO_SKIP_REAL_PODMAN=1. Scenario workers still probe and run their real-podman classes.
- why: S26 registered test_s26_container_dispatch as component (no process, no socket; S26 STATUS) and it imports the
  fakes of two scenario modules whose import ran `podman info`; the worker guard refused that import (the S26 builder ran
  with COCOLO_SKIP_REAL_PODMAN=1, so it never saw it). The guard and the layer stay as they are.

## A10 (S26-OFF x O0c M11, log 692): product, no assertion changed
- project_driver.py `_register`: the S20-6 login admission (`_admit_container(key[0], prospective.route['provider'])`)
  runs only in container mode; process mode registers exactly as before S26 (S26-OFF). It used to read the route's
  provider even with containers off, so the M11-1 registration tests' context (no route) errored. The container-mode
  order (admission before the registration slot) is unchanged.

## A11 (lifetime-cap guard, log 624): registry entries, one product line, two new tests; no assertion changed
- tests/lifetime_caps.json: `runner_lifetime.py::start` checks 1 -> 0 (A4R-5 moved its bound into
  `runner_records.read_bounded(path, STATE_MAX)`; same test). New entries, each with kind, end and (count/bytes) a
  past-the-limit test: adapters/codex_runner.py::_keep_text, adapters/runner_usage.py::read, runner.py::log_event,
  runner_proc.py::__iter__ (A4R-5); runner.py::_unanswered (A4R-8); runner_proc.py::restore and ::release_check
  (A4-T custody, validation); launch_journal.py::entries (A4D-1, read_only); test_receipt.py::_set_aside_locked (A3X4-1).
- product (runner.py `_answer_turn`): the A4R-8 re-send count (`_requeued`) is removed when its question is answered;
  before, it was never removed for the runner's life. New test `test_a_requeue_count_ends_with_its_answered_question`
  (A4R-8): red on this branch (count kept after the answer) -> green.
- new test `test_events_log_past_its_bound_keeps_its_newest_lines` (A4R-5): the events log past a reduced
  EVENTS_LOG_MAX is cut to its newest lines, read only through `read_tail`; green on the A4-R code (registration evidence).
- for the primary/owner: `test_receipt.py::_set_aside_locked` (A3X4-1) has no automatic end by its requirement: once
  MAX_UNSOUND_KEPT (8) unsound receipts are kept, a further tampered receipt refuses that save until the owner removes
  the kept `.unsound-*` files. Registered as accepted; flagged.

## A12 (A4D-4 x S35-R2-H3, log 628): tests/test_s35_health_spiral.py `test_R2_H3_review_rounds_come_from_the_review_runner_records`
- old: each review round ran the review runner stages ('worker', 'verify').
- new: ('worker', 'verify', 'finish'). Every assertion unchanged.
- why: A4D-4 (accepted) writes the review record in `finish`, after both stage bindings verified, never in `verify`;
  without `finish` no round was recorded, so the spiral check saw none. (Not a new count limit, as first read.)

## A13 (0.8.87 bump; mirrors 852ea2bd)
- packages/claude-agents/tests/test_previous_release_catalogue.py: `assertEqual(46, len(released_bundles(...)))` -> 47
  (twice; comment lists 0.8.86, "last forty-six: same bundle"): the catalogue gains the 0.8.86 record.
- test_b4t_native_p69: floor `'0.8.86'` -> `'0.8.87'` (assertEqual and check_floor); test_b4t_takeover_store
  FloorTests: `[(1, '0.8.86')]` -> `[(1, '0.8.87')]`, the refused older versions gain '0.8.86', test renamed
  `..._0884_and_0885` -> `..._0884_0885_and_0886`. Why: IP-G (decision 370): the floor this build writes is its own
  PACKAGE_VERSION.

# Round 3 (brief-r3.md: A4T-5, A3X4-2)

## A14 (A3X4-2): tests/test_host_commands.py `OWNER_COMMANDS` gains `kept-receipts` (additive)
- old: the owner-only command set ended with `cleanup-leftover-folders`.
- new: the same plus `kept-receipts`. Both assertions on the set (it is a subset of the real subcommands and disjoint
  from PRIMARY_HOST_COMMANDS; the rule text never names an owner command) now also cover the new command. Stronger,
  nothing removed.

## A15 (A3X4-2, A4T-5): tests/lifetime_caps.json registry (data the guard checks; no assertion changed)
- new sites: `runner_proc.py::snapshot` (count, A4T-5, test `test_a_snapshot_past_the_group_limit_says_so_and_custody_is_unknown`)
  and `test_receipt.py::_why_kept` (validation: the size check before reading a kept receipt).
- `test_receipt.py::_set_aside_locked` `ends`: "it ends only when the owner removes the kept `.unsound-*` files" ->
  "it ends when the owner moves it out with `cli.py kept-receipts --store <folder> --move` ... which the refusal names"
  (A3X4-2 is that end; kind, checks and test unchanged).

## Unchanged by round 3
- The full-store refusal keeps its reason code `receipt_not_stored` (tests/test_a2a3_followups.py
  `test_a_tampered_stored_receipt_is_kept_aside_and_reported` and tests/test_audit_a3_records.py pin it); only its
  message changed, from the generic "could not be stored safely" to one naming `kept-receipts` (no path in it).

## A16 (A4T-6, round 3b): tests/lifetime_caps.json gains `runner_proc.py::record` (count; no assertion changed)
- ProcGroup.record compares its started processes with CUSTODY_DESCENDANTS_MAX to mark a cut group; registered with
  its end and test `test_a_group_past_the_descendant_limit_is_marked_and_custody_is_unknown`. New tests only
  (tests/test_a4t_custody.py TruncatedDescendants); no existing assertion changed or removed.

## A17 (A4-T fix round 1 seams, merge of batch/0886): tests/lifetime_caps.json follows the runner_proc.py checks (no test assertion changed)
- `runner_proc.py::record` (count, 1 check) -> `runner_proc.py::_listed_descendants` (count, 1 check, same test
  `test_a_group_past_the_descendant_limit_is_marked_and_custody_is_unknown`): A4-T fix round 1 gave RecordedGroup.record
  the same descendant cut as ProcGroup.record (2 checks under one key); both now call the one helper
  `_listed_descendants` (behaviour unchanged: same list, same `descendants_truncated` mark, a restored group's existing
  mark still wins).
- `runner_proc.py::release_check`: checks 1 -> 2 (validation): the oversized descendant list refusal is added to its
  `ends`; test `test_release_checks_every_descendant_and_refuses_malformed_records` named.
- new `runner_proc.py::__init__` (validation, 2 checks): RecordedGroup refuses an oversized descendant or uncertainty
  list as unreadable (unknown custody); test `test_release_checks_every_descendant_and_refuses_malformed_records`.
