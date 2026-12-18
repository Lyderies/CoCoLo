# E4a STATUS — proxy changes ready for integration review; acceptance pending

COCOLO-EXCEPTION via tools/cocolo-builder.sh; fix/114-e4a at batch/0.8.114 (5f96502b8).
Runner OFF; containers OFF; synthetic inputs only; every test command uses COCOLO_SKIP_REAL_PODMAN=1.
No commit, push, install, real sign-in, credentials or real container access.
Red-test file: packages/codex-agents/tests/test_g4_e4a_proxy.py. All changes remain uncommitted; primary must commit requirements/red tests before implementation/green metadata.

## D1902 scope extension results (2026-12-18)

Requirement first: REQUIREMENTS.md records the authorized H-G4E4A-2 test half and H-G4E4A-3 boundary update before this extension's red run. No production source, registry or generated file was changed during this extension. No commit was attempted.

Red wrapper: tests.test_golive_proxy_transport, tests.test_s15_contract_caps, tests.test_lifetime_cap_guard and tests.test_golive_activation; 133 tests / 17.201 s, four failing assertions/subcases and two sandbox socket errors. Red-test files for this extension: packages/codex-agents/tests/test_golive_proxy_transport.py (both fallback close-target subcases, attempts 2 rather than 1) and packages/codex-agents/tests/test_s15_contract_caps.py (expected 2156 bytes, actual 1115). The fourth failure is the unchanged activation K2 baseline.

Applied under D1902/D1849: prose-only owner.record_attempt fixture -> stable synthetic completion_id per each of four subcases (G4E4A-7); unsequenced input-row byte size -> actual sequenced serialized row size under fixed fake monotonic_ns (G4E4A-5). Exact old -> new entries are under assertions.md's Applied heading. All existing assertions, all four close-fault subcases and the exact two-row ceiling / two-rotated-and-one-current boundary remain.

Post-edit complete 12-module command below, including test_s15_contract_caps: 406 tests / 53.710 s (four wrapper lanes), one baseline activation K2 failure and 17 sandbox socket errors. Both authorized tests are green, including all four completion close-fault subcases; all 22 E4a tests pass. test_review_verdict_required reports metadata_errors=[]. There are no new/retagged tests or requirement IDs in this extension. Ruff 0.16.3 check . and git diff --check pass.

Remaining failure: test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing, custody['boot'] is None. Socket errors: 15 test_run_network local-bind EPERMs and the two transport native tests (listener startup refusal and partial-TLS-response bind EPERM). Existing real-Podman and Linux-only process-proof skips remain. Automatic approval review rejected the fake-only full native retry with "approval request failed"; no native run or native pass is claimed. H-G4E4A-1 remains open for primary native verification.

H-G4E4A-3 is unit-proven by its preserved byte-boundary assertions. H-G4E4A-2's test half is unit-proven; its caller half becomes follow-up E4a2 after F5 merges. container_launch.py remains untouched. Acceptance still needs the outgoing native/review and ordering-obligation resolution below. No run remains in flight; no raw logs or evidence files were written into the repository. Wrapper-managed temporary evidence remains for owner cleanup.

## Incoming IDs and scope

UAB6: proxy obligations mapped to G4E4A-1..9 below. D1849 authorizes assertion pins; D1891 supplies accepted E1e code. D1902 extends scope to the two existing tests documented in assertions.md; received H-G4E4A-2 (test half) and H-G4E4A-3 are applied below.
H-G4E1E-1/-2 remain with E1f/primary, open; no E1f-owned tests or evidence were changed.
Retained UAB1/UAB3/UAB5 protections; UAB2 belongs to E3, UAB4/journal UAB6 to E4b, UAB7 to E5, H-U17A to F9.
E1f owns the admission real-waiting test, fstat test, dedup/owner overlap tests, E1e native evidence, stderr-only evidence and allow records on refused CONNECT.
not in E4a files: E4b (_attempt/retry_at). Also untouched: broad except in _cleanup_stopped, on_gone during pending cleanup, journal.stopped OSError, launcher _network_lock docs.

## Requirement evidence (tests.test_g4_e4a_proxy)

| ID | Deterministic evidence and outcome |
| --- | --- |
| G4E4A-1 | test_inprocess_peer_refused_before_head_read and test_listener_peer_refusal_precedes_read_and_is_not_recorded_twice: red (makefile called before peer rejection) -> green in both acceptors. Production peer RPC also audits once. |
| G4E4A-2 | test_each_forward_refreshes_rotated_then_revoked_credentials: two distinct fake tokens reach upstream, revocation prevents a third send. Initial red run refused the second request; a combined run later exposed the exiting completion-helper race. test_success_waits_for_completion_helper_exit_before_next_forward deterministically holds helper exit: red (successful caller already returned) -> green after joining BOTH worker and helper within the existing deadline. No credential cache was introduced. |
| G4E4A-3 | test_record_limit_valueerror_becomes_one_named_refusal: red (zero durable rows) -> green; test_oversized_record_refuses_once_and_next_record_recovers: red (oversized row allowed) -> green, including subsequent bounded rotation. test_limit_refusal_is_bounded_with_escaped_fields_and_never_truncates_identity: red (fallback ValueError escaped) -> green. Production owner test confirms audit_required and exactly one named record_limit_invalid refusal. |
| G4E4A-4 | test_relative_and_absolute_paths_share_stable_absolute_writer: red (writer.path remained relative) -> green. Shared-instance identity and mismatched-limit rejection already passed; kept unchanged. Configuration construction uses RecordLimitError (a named ValueError subclass); the standalone CLI catches it. test_cli_invalid_and_conflicting_record_limits_refuse_without_listener was red in both subcases (uncaught configuration ValueError), then green: exit 2, named reason, one audit row, no listener, original shared writer preserved. Request-side persistence ValueErrors become audited OSError refusals. |
| G4E4A-5 | test_read_records_keeps_cross_destination_append_order: red (destination grouping) -> green. Eight rows, both main/refusal rotations, identical timestamps, reversed directory listings, repeat reads, run filter and absent run all checked. Fixture correction is recorded in assertions.md. |
| G4E4A-6 | Listener peer/CONNECT/forward owner refusals avoid a second record RPC; local malformed input records once. Malformed RPCs never falsely claim audit acknowledgment. test_owner_connect_record_oserror_does_not_request_second_refusal: red (recorded marker absent after durable fallback) -> green. Production owner limit failure also leaves exactly one row. |
| G4E4A-7 | test_completion_uses_identity_and_never_reason_or_body_text: red (all prose/body/message cases treated as completed) -> green. Valid nonempty completion_id works despite changed prose. test_invalid_completion_fields_do_not_deduplicate_ordinary_attempts: empty string, zero, list and dict each red (second attempt lost) -> green; None also covered. |
| G4E4A-8 | test_record_lock_is_outermost_and_fallback_is_independent: red (writer -> record.lock) -> green (record.lock -> writer -> persistence, balanced release). Fallback remains independent of that main lock. |
| G4E4A-9 | test_competing_shared_writer_cannot_append_under_held_outer_lock and test_malformed_and_nonobject_rows_do_not_hide_following_valid_rows passed on base and remain green. New negative invalid-ID and escaped-field cases were red -> green as above. No positive-only claim substitutes for negative evidence. |

Latest focused wrapper: 47 tests / 9.705 s, all 22 E4a tests and 7 lifetime tests pass; only the baseline activation K2 failure remains (custody['boot'] is None). Final validation is below.
Initial base red wrapper: 37 tests / 8.849 s, 8 new failing assertions plus the sequential-forward error; baseline activation K2 also failed. No native pass is claimed from sandbox runs.

## Implementation and compatibility

RecordLog.lock is now the outer main-record mutex: record.lock -> writer -> optional completion flock -> destination flock. Fallback keeps its independent writer/destination locking, admission and deadline behaviour. This supersedes only the old main lock ordering description in E1e STATUS; E1e custody/audit/deadline obligations remain.
Each persisted row gets an internal _record_sequence from the host monotonic clock at append admission; read_records sorts it and removes that internal field from the public dictionary. This orders retained rows across both destinations/rotations on a host boot. Legacy unsequenced rows remain in fixed file/line order before sequenced rows. Clock/boot-spanning migration and concurrent physical syscall completion order are not established by the sequential ordering proof.
Oversized rows refuse before rotation/append. Limit fallback has at most four 32-character printable routing summaries and retains completion_id exactly only when its JSON representation fits 256 bytes. Otherwise the identity is omitted and completion_recorded stays False; it is never truncated into a false completion identity. The minimum 1024-byte bound holds even for escaped input.
The legacy completed argument remains accepted for call compatibility but cannot override structured identity. container_launch.py still passes/sets its legacy reason-string-derived flags; RecordLog ignores those incoming completion flags. The remaining caller cleanup belongs to the primary's integration handoff below.
No raw test logs/evidence were added to the repository. Wrapper-managed temporary evidence is retained for owner cleanup.

## Outgoing hand-offs

| ID | Source | Exact obligation / proof / receiver / stage |
| --- | --- | --- |
| H-G4E4A-1 | test_g4_e4a_proxy.py; login_proxy.py:_serve/listener_worker; validation | Run the complete 12-module codex command below natively with fake-only environment, plus canonical metadata/lint; retain process/socket and platform skip outcomes. native / primary / before E4a acceptance and G4 activation. |
| H-G4E4A-2 | container_launch.py:604-623; assertions.md | Test half applied under D1902: stable completion_id per each of four subcases, all original assertions retained. Caller half remains open: replace reason-string-derived completion flags with valid structured completion_id at all three caller sites. container_launch.py is untouched while F5 edits it. unit + production-entry proof + review / follow-up E4a2 after F5 merges / before merge acceptance. |
| H-G4E4A-3 | test_s15_contract_caps.py:421-432; egress_proxy.py:_persist; assertions.md | Applied under D1902: serialized byte fixture includes internal sequence metadata with a fixed fake clock; exact two-row ceiling and two-rotated/one-current boundary assertions retained. Verification is recorded in the D1902 extension results below. unit / primary integration review / before merge acceptance. |
| H-G4E4A-4 | REQUIREMENTS.md; assertions.md; new test module | Commit red requirement/tests before green implementation/pins/catalogue; obtain independent review of UAB6 and the record shape/order changes. review / primary / before merge. |

Final codex command (from control checkout; no real Podman):

```
COCOLO_SKIP_REAL_PODMAN=1 tools/run-tests.sh ~/Code/temp/g4e4a fix/114-e4a codex tests.test_g4_e4a_proxy tests.test_golive_proxy_transport tests.test_golive_logins tests.test_golive_routing tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_golive_git_inventory tests.test_run_network tests.test_s15_contract_caps tests.test_container_launch tests.test_review_verdict_required tests.test_s14g_hold_queries
```

## Prior validation before the D1902 scope extension

| Check | Result |
| --- | --- |
| Complete 12-module codex command above | 406 tests / 52.611 s; 4 failing subcases and 17 sandbox socket errors. All 22 E4a tests pass in this combined process run. |
| Canonical --module codex:tests.test_g4_e4a_proxy | 22 tests, one unit, 0.8 s; failed_units=[], metadata_errors=[]. |
| Root wrapper: test_generate_test_metadata, test_s1_launch_metadata, test_test_framework, test_s33d_terminal_release | 73 tests / 21.588 s, all pass; metadata_errors=[]. |
| Catalogue regenerated twice | Byte-identical SHA256 2588cec30a64154ace3c3d9f286a6495fd8987572b78a3940b3fac22f5ca177d. |
| Pinned ruff 0.16.3 check . and git diff --check | Pass. |
| Native retry | Automatic approval review rejected the fake-only full codex retry with “approval request failed”; no native pass claimed. H-G4E4A-1 remains open. |

The prior combined failures were exactly: the two fallback close-target subcases in test_durable_append_close_errors_do_not_duplicate_completion (legacy prose-only completion fixture; H-G4E4A-2), the serialized-size assertion in test_launch_journal_file_marker_and_rotation_cross_byte_limits (H-G4E4A-3), and the baseline activation K2 assertion custody['boot'] is not None. D1902 subsequently authorized the two fixture updates; every original assertion is retained.
The 17 socket errors are 15 run_network local-bind EPERMs plus the transport native listener startup refusal and native partial-TLS-response bind EPERM. Existing skips remain: real Podman disabled and the Linux-only trusted-listener process proof. No run is left in flight.
Other combined modules are green: golive_logins, golive_routing, lifetime_cap_guard, golive_git_inventory, review_verdict_required and s14g_hold_queries. container_launch has no failures (its Linux-only process proof is skipped); transport has only the two old completion subcases and two socket errors described above.
The relevant schema/record enumerators found by targeted source search are the proxy transport, container_launch, run_network and s15_contract_caps modules; all were included. Learning-source/backup/refusal-reply catalogues describe other records, not the egress log. The count-limit audit modules were included as required.

Acceptance remains blocked on the outgoing integration/native/review obligations. In particular, the host-boot/concurrent append-admission ordering limitation described above is not evidence for a stronger physical-append or reboot-spanning order guarantee; primary review must resolve that against G4E4A-5 without weakening the requirement.

Tested SHA256 identities:
- login_proxy.py: ff6691c6251727dfd95e8d9835ba28162b87dd9e2452dbac6d9e8a0e6e4d0792.
- egress_proxy.py: 1da1f36cbb01dd0dfd6932c26264d71e5439b20b65d276bc8442d6faa26c072c.
- test_g4_e4a_proxy.py: e3becc594af7cd9426ecfbf3fb0435ded8b957dc4c4fc39ce9abfdcec60c8f38.
