# G4 E1 status — round b, 2026-12-17

Implementation complete within scope; primary acceptance pending native checks,
catalogue registration and candidate re-pins. Runner stays OFF. No service
actions, install, push or commits. Base `731b59aabe8e4608e44fc329d55dedd4838b6f2b`,
branch `fix/113-e1`. COCOLO-EXCEPTION via the primary's cocolo-builder.sh launch.

Round a correctly stopped at the cross-lane boundary. Round b authorizes only
TrustedRunOwner.record_attempt and direct helpers in container_launch.py. Its
sole change is except TimeoutError -> except OSError (includes TimeoutError).
No machine_for or other launcher edit; no existing assertion or fixture changes.

## Final behavior

- UAB5: complete short writes, reject zero progress, roll back failed prefixes
  under the writer/file locks; advance size only after the complete write.
- UAB1: ordinary completion OSError sets audit_required and retries the separate
  refusal log with completion context. Fallback failure preserves stderr evidence
  and the original exception; caller receives a sanitized proxy refusal.
- UAB3: worker completion and timed-out caller share an exactly-once completion
  callback under the lifecycle mutex. The worker logs before signalling done;
  the caller logs an uncertain outcome if cancellation leaves the worker pending.
  Record failure withholds the response. Existing record shape/reason remain;
  decision=error describes an unsuccessful/uncertain exchange.
- D1854: retirement event.set (also used by owner callbacks) shares the lifecycle
  mutex with send admission. No new send is admitted after retirement; admitted
  sends are in flight and cancellable without holding that mutex over upstream
  I/O. Completion survives stop even before forward's caller resumes.

## Requirement -> red -> green

Requirements updated before tests; each test failed before its matching runtime
fix. All names below belong to TransportTests in test_golive_proxy_transport.py
and begin with test_. All eleven pass in the final affected run.

| Clause | Test suffix | Observed red |
| --- | --- | --- |
| UAB5 short write | short_audit_write_keeps_the_complete_json_row | no complete row |
| UAB5 zero progress | zero_audit_write_refuses_instead_of_claiming_success | no OSError |
| UAB5 failed prefix | failed_short_write_does_not_corrupt_the_next_record | next row lost |
| UAB1 | completion_oserror_retains_refusal_row_and_marks_owner | audit_required=False |
| UAB3 timeout | send_timeout_still_records_completion_under_lifecycle_mutex | no completion |
| UAB3 non-2xx | non_2xx_still_records_completion_under_lifecycle_mutex | no completion |
| UAB3 deadline | deadline_cancel_after_send_still_records_completion | no completion |
| UAB3/D1854 | retirement_racing_inflight_send_keeps_completion | no completion |
| D1854 pre-send | retirement_before_send_admission_prevents_send | send after retirement |
| D1854 owner callback | direct_owner_retirement_uses_the_send_admission_mutex | retirement bypassed mutex |
| UAB3/D1854 stop proof | stop_keeps_completion_before_forward_caller_resumes | stop returned without evidence |

Completion capture asserts lifecycle mutex ownership. Tests extend existing
U21C2-R3/R4 registry requirements; no new IDs/modules. Existing test method ASTs
match HEAD exactly (assertions.md). red-tests.patch isolates the final test diff
for the primary's red commit; runtime remains uncommitted for its green commit.

## Validation

Named wrapper, COCOLO_SKIP_REAL_PODMAN=1; seconds are the slowest lane:

| Run | Checks / seconds | Result |
| --- | --- | --- |
| Initial red: transport + both guards | 64 / 8.484 | 8 feature reds + K2; 2 sandbox socket errors |
| Initial green: same modules | 64 / 8.726 | features green; K2 + 2 socket errors |
| Boundary red: same modules | 66 / 8.867 | 2 feature reds + K2; 2 socket errors |
| Failed-prefix red + both guards | 26 / 8.632 | prefix regression red + K2 |
| Final affected | 204 / 31.383 | 183 pass, 2 skip, 17 socket errors, K2 + catalogue failures |
| Root generator + launch metadata | 9 / 20.238 | 2 pending-catalogue failures |

Final affected modules: tests.test_golive_proxy_transport, tests.test_container_launch,
tests.test_golive_logins, tests.test_run_network, tests.test_s15_contract_caps,
tests.test_lifetime_cap_guard, tests.test_golive_activation,
tests.test_review_verdict_required. This base has no test_egress_proxy* or
test_login_proxy* modules; coverage lives in the modules above.

Final canonical parallel_tests named-module run: 42 proxy checks / 7.359 s,
40 pass, 2 sandbox socket errors; runner elapsed 8.0 s, preflight 13.655 s.
metadata_errors contains precisely 11 missing new check names. Generated scripts
are outside this lane's allowed files, so canonical catalogue is unchanged.
catalogue.patch proposes exactly those 11 additions, generated twice identically.
Read-only metadata validation substituting that proposal gives metadata_errors=[];
this is not claimed as canonical acceptance. Repository-wide ruff and diff-check pass.

Private evidence retained for owner cleanup under /private/tmp: g4e1-final-affected.log,
g4e1-final-metadata.log, g4e1-root-metadata.log, g4e1-roundb-red-boundary.log,
g4e1-roundb-red-partial.log, g4e1-static-evidence.json, g4e1-catalogue-final-*.json.
Initial red/green TMPDIRs: /private/tmp/claude-501/rt-g4e1-9232 and rt-g4e1-9669.
Final TMPDIR: /private/tmp/claude-501/rt-g4e1-13189; framework: /private/tmp/pt48ghz2nf.
All test runs finished; raw logs stay private.

The approval system rejected the requested unsandboxed wrapper rerun with
"approval request failed". No native acceptance is claimed.

## Outgoing hand-offs

| ID | Source | Obligation | Proof / receiver / stage |
| --- | --- | --- | --- |
| H-G4E1-1 | REQUIREMENTS.md UAB3/D1854; login_proxy.py forward/stop | Run the entire final affected module list natively, including both proxy socket tests and run_network socket checks; establish activation K2. Existing Linux listener evidence remains platform-dependent. | native / primary / G4 sub-gate 4.7 before acceptance |
| H-G4E1-2 | catalogue.patch; REQUIREMENTS.md validation | Apply/regenerate eleven check entries, regenerate twice identically after integration, require canonical parallel_tests metadata_errors=[], root test_generate_test_metadata + tests.test_s1_launch_metadata and codex tests.test_review_verdict_required. Re-pin the three changed runtime module digests where candidate registries require it; builder changed no pins. | unit + review / primary / before E1 acceptance |
| H-G4E1-3 | red-tests.patch; REQUIREMENTS.md order | Primary commits requirements/tests red before runtime green; stage named files. No builder commit authorized. | review / primary / before E1 acceptance |
