# G4 F6 status

Implementation complete, uncommitted on fix/113-f6 (base 731b59aab). Runner OFF.
Initial verification and accepted requirements preceded tests and code; see REQUIREMENTS.md.
No prohibited lane files were changed. Billing release needed no production change.

## Evidence and implementation

- G4F6-OWNER / D1252: the outside-run factory and unlocked-descriptor tests were red
  before the Runner change; direct construction was separately demonstrated red
  before the constructor change. All three now pass in test_g4f6_owner.
- Construction now enters only through runner.py:720, with a scoped ContextVar
  and the runner authority mutex. The constructor checks the scope before adapter
  initialization (adapters/contained_transport.py:113). Actual owner-store, run
  thread, inode and OS lock checks are at runner.py:698. Shutdown clears run scope.
- G4F6-RELEASE: test_production_release_refuses_concurrent_registered_runner_then_succeeds
  passes with a real run thread, real session registration and real OS locks.
  Production caller: runner.py:3516 (runner.main -> _owner_command -> release_billing_record).
  Registration fencing and project locking remain at runner.py:3039 and :3067.
- Existing assertions changed: none. Native fake-client and low-level transport
  fixtures isolate the new authorization boundary; the F6 scenario restores and
  exercises the real constructor check, run scope and locks.

## Validation

- Final named codex run: 192 tests, 27.711 seconds, 191 passed. Only failure:
  test_golive_activation.OrchSubcommandTests.test_u1k2_each_control_route_succeeds_with_its_effect_and_starts_nothing
  (boot identity unavailable in sandbox), also reproduced before production changes.
  Includes all four F6 tests, lifetime_cap_guard, routing, transport, accounting,
  usage acceptance, s32_runner and review_verdict_required. Catalogue metadata_errors: [].
- Root test_generate_test_metadata + test_s1_launch_metadata: 9 passed, 19.055 seconds;
  metadata_errors: []. Ruff 0.16.3 and git diff --check passed.
- Catalogue regenerated twice: identical SHA256
  1f24f5025bd5d9fb5fb94907912663b4eff9ade79ace4ab2f4e44b96ab80e3e6.
- Scheduler validation of every touched test module completed in 60.3 seconds,
  with metadata_errors: [].
  Custody process tests failed on unavailable process inspection; lifetime worker
  hit the explicit 60-second cap and its owned process group was reaped. This is
  not a green native process result. Retained record:
  /private/tmp/g4f6-metadata-final.json.run.json.
- Earlier 17-module process run reached the wrapper's 900-second limit in the audit
  lane; completed lanes also showed unavailable process/boot identity. No runs
  remain in flight. Native execution and explicit PID interruption requests were
  rejected because approval requests failed; no permission bypass was attempted.

## Primary red / green commits

No commits were made, as requested. For the red commit, stage REQUIREMENTS.md,
tests/requirements/g4f6.json, the new test_g4f6_owner.py, its three module registry
entries and the regenerated catalogue against the base. The tests deliberately
tolerate the missing constructor helper on the base. Put production changes,
existing fixture updates and this final status into the green commit. Repeat the
named native run before acceptance; sandbox evidence does not replace it.

## Outgoing hand-offs

- H-G4F6-NATIVE-1 — source: BUILDER-RULES-0.4.0.md native-run rule and this validation
  section. Proof: native. Receiver: primary, G4 sub-gate 4.8 acceptance. Run the
  complete affected process list below, require green (including boot identity),
  and inspect retained process evidence/cleanup before acceptance.
- H-G4F6-LIVE-1 — source: docs/requirements/s26/U21-CHECKLIST.md:27 (H-N19).
  Proof: live. Receiver: U21 entry re-check, before activation. Confirm construction
  and release behavior on the installed owner-store runner; this unit supplies
  disposable-thread/OS-lock evidence only. Runner stays OFF meanwhile.

Native affected command (use the control checkout's tools/run-tests.sh):

```text
tools/run-tests.sh ~/Code/temp/g4f6 fix/113-f6 codex tests.test_g4f6_owner tests.test_golive_routing tests.test_golive_transport tests.test_golive_scope tests.test_golive_scope_process tests.test_lifetime_cap_guard tests.test_golive_activation tests.test_s32_runner tests.test_s32_runner_lifetime tests.test_audit_a4r_runner tests.test_a4t_custody tests.test_golive_usage_acceptance tests.test_golive_accounting tests.test_runner_check_authority tests.test_golive_helpers tests.test_golive_spawn_guard tests.test_review_verdict_required
```
