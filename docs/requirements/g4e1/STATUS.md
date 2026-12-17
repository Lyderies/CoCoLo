# G4 E1 status — fix round 1 of 2, 2026-12-17

COCOLO-EXCEPTION via tools/cocolo-builder.sh; branch `fix/113-e1`, base
`3f602f4d8`. Runner stays OFF. Only the three scoped runtime files changed;
container_launch.py changes are confined to TrustedRunOwner.record_attempt.
Verifier corrections H1/H2/M1–M4 are implemented. Native acceptance and commits
remain pending. No services, installs, pushes or merges were performed.

## Behavior and evidence

All test names below are TransportTests in tests.test_golive_proxy_transport.
The final tests were run against the exact original runtime before restoring
the implementation. The red patch is fix1-red.patch (requirements/assertions/tests
only); preserve that first when the primary creates the red commit.

| Finding | Regression evidence | Red on base -> corrected behavior |
| --- | --- | --- |
| H1 / UAB3 | test_completion_recorder_raises_once_other_participant_retains_one_row | one attempted write, no row -> retry, exactly one retained row |
| H1 / UAB3 | test_completion_evaluation_raises_still_retains_error_row | exception escapes worker and loses evidence -> error row and public refusal; background exceptions asserted |
| H1 / UAB1 | test_failed_main_and_fallback_leave_completion_retryable | no retained completion -> caller retries successfully; audit_required remains set |
| H1 / UAB1 | test_recordlog_timeout_completion_fallback_retained_exactly_once | duplicate refusal rows -> exactly one retained fallback; audit_required set |
| H1 / UAB1 | test_durable_completion_fallback_is_not_duplicated | preservation check passes both revisions; successful fallback marks completion persisted despite public refusal |
| H2 / UAB3 / D1854 | test_blocked_recorder_does_not_block_retirement_deadline | stop blocked behind recorder -> stop returns False within deadline, retirement published, custody retained, subsequent request sends nothing |
| M1 / UAB5 | test_failed_rollback_refuses_later_append_including_new_writer | later append corrupts a row -> both current and fresh writer refuse; partial file unchanged |
| M2 / UAB3 | test_timely_success_survives_logging_across_deadline | timely success refused after logging -> returns original 2xx; clock advanced only after completion logging is entered |
| M3 / UAB3 | test_deadline_cancel_after_send_still_records_completion | caller recording while worker pending, then exactly once after explicit late-send release; close cannot release send |
| M3 / UAB3 | test_stop_keeps_completion_before_forward_caller_resumes | explicit resume event replaces two-second pause; outcome asserted in main thread |
| M4 / D1854 | test_retirement_before_send_admission_prevents_send; test_blocked_recorder_does_not_block_retirement_deadline | existing race forbids late admission; new post-retirement request proves send count unchanged |

Assertions old -> new: completion callback requires lifecycle mutex owned ->
requires it released (H2); deadline cancellation closes/releases worker -> worker
must remain pending until explicit release, with exactly one row after joining
(M3); paused caller resumes after two seconds -> explicit event; background
assertRaises -> main-thread result assertion plus captured thread exceptions.
See assertions.md. No other existing assertions were removed or weakened.

## Lock order and admitted-operation interpretation

Paths below are relative to
packages/codex-agents/native-package/.codex/orchestration/codex_agents/.

- login_proxy.py:490 constructs the lifecycle mutex as threading.RLock;
  _Retirement.set at :386 takes it. stop at :832 takes it then calls set at
  :833: nested retirement is deliberately reentrant. Owner entry points include
  container_launch.py:717 (release) and :1686 (custody completion).
- Completion lock at login_proxy.py:406 serializes worker/caller persistence.
  complete at :684 takes completion_mutex -> lifecycle mutex (:685), decides
  once, releases lifecycle at :697, then invokes the writer at :700. It marks
  recorded only after callback success (:707), or an exception explicitly marked
  after a retained fallback (:705; container_launch.py:599–603).
- _Forward.mutex (:402) protects upstream attachment (:424) and snapshots for
  cancel (:432); both scopes release it before upstream.close or lifecycle
  acquisition. Worker cleanup (:453–466) owns neither mutex when calling finish.
- stop snapshots under lifecycle (:837–846), releases it before cancel (:847)
  and joins (:849–853). It never acquires completion_mutex or the record writer.
  Joined workers therefore cannot wait on a lifecycle mutex held by the joiner.
- RecordLog.write takes the writer lock at egress_proxy.py:295, then the main
  flock at :307; _append runs at :311, including ftruncate rollback (:381–385),
  under both. A failed rollback leaves an unterminated tail; :361–365 refuses
  another append BEFORE rotation, including a fresh RecordLog. Refusal appends
  use their independent flock (:338–344). A timeout fallback may run while the
  writer lock remains held (:314–324), but the main flock is already released
  (:313). Writer code never calls transport or acquires lifecycle/_Forward locks.
- The edges are completion -> lifecycle, completion -> writer -> file flock,
  and writer -> refusal flock. No lifecycle -> completion/writer edge or
  _Forward -> lifecycle edge exists on these completion/cancel paths; no ABBA.
  Existing startup/recovery/stop cleanup still perform their own bounded adapter
  and filesystem work under lifecycle; they do not acquire the record writer.
- Send admission at login_proxy.py:738–741 checks cancellation and peer readiness
  under lifecycle; physical send is outside it at :742. Per REQUIREMENTS.md's
  admitted-operation text, physical send may start after retirement ONLY for
  an operation already admitted before retirement. Retirement closes admission;
  it cannot retract an instruction already admitted for execution. ready at
  :628–629 checks the retirement event, including direct owner callbacks.

## Validation

All runs used COCOLO_SKIP_REAL_PODMAN=1 and the named wrapper. No run is in flight
at hand-off. Raw logs remain private; the summaries below are the durable evidence.

| Run | Result / seconds |
| --- | --- |
| Final red on original runtime | 50 checks, 13 failure reports (includes captured worker exception), 2 socket errors / 9.065 s |
| Initial green with both guards | 73 checks; regressions pass, activation K2 failure + 2 socket errors / 9.688 s |
| Final affected module list below | 212 checks: 192 pass, 2 skip, 17 socket errors, existing activation K2 failure / 30.991 s; metadata_errors=[] |
| Root test_generate_test_metadata + tests.test_s1_launch_metadata | 9 checks OK / 18.180 s; metadata_errors=[] |
| Canonical parallel_tests --module codex:tests.test_golive_proxy_transport | 50 checks: 48 pass, 2 socket errors / 7.861 s module; metadata_errors=[] |

scripts/test-requirements.json regenerated twice byte-identically after the final
new tests. Eight test methods added, existing requirement IDs reused; nine check
links added across U21C2-R3/R4. Repository-wide pinned ruff and git diff --check pass.
The final code has no test assertion changes after its final red run.

Native rerun required for the complete codex list (prefix every suffix with
`tests.`): test_golive_proxy_transport, test_container_launch, test_golive_logins,
test_run_network, test_s15_contract_caps, test_lifetime_cap_guard,
test_golive_activation, test_review_verdict_required. Socket coverage specifically
includes both TransportTests.test_native_* cases and all 15 run_network listener
cases; launcher/listener process coverage also needs native execution. Repeat root
test_generate_test_metadata and tests.test_s1_launch_metadata on committed head.
Use tools/run-tests.sh <worktree> fix/113-e1 codex <list above>.

Raw evidence retained under /private/tmp for owner cleanup: g4e1-fix1-final-red.log,
g4e1-fix1-final-affected.log, g4e1-fix1-root.log, g4e1-fix1-canonical.log,
g4e1-fix1-catalogue-final-first.json; canonical artifacts in ptlua56u20.
Old red-tests.patch and catalogue.patch predated this round and were left untouched.
The final regression patch is fix1-red.patch.

The sandbox blocked Git index writes in the shared control repository. Automatic
approval review rejected the required tools/commit.sh escalation with
"approval request failed"; no red or green commit was created. The same automatic
approval review rejected the native test rerun. No native acceptance is claimed.
Primary must commit tests/requirements/assertions first (red), then the scoped
runtime, regenerated catalogue and STATUS (green), via tools/commit.sh. The failed
commit did not change HEAD. All work remains in this worktree for that sequence.

## Outgoing hand-offs

| ID | Source | Obligation | Proof / receiver / stage |
| --- | --- | --- | --- |
| H-G4E1-1 | login_proxy.py:681–707,829–869; validation above | Run complete named list natively, including socket/process tests and activation K2; record acceptance on candidate. | native / primary / before G4 sub-gate 4.7 acceptance |
| H-G4E1-2 | scripts/test-requirements.json; validation above | Canonical registration now verified; primary re-pins changed runtime digests where required and validates catalogue on committed candidate. | unit + review / primary / before E1 acceptance |
| H-G4E1-3 | fix1-red.patch; failed commit evidence above | Create tests-first red then green commits using tools/commit.sh; automatic approval prevented builder commits. | review / primary / before E1 acceptance |
