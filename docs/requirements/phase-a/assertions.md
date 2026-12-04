# Phase A2 assertion changes

Authority and reason for every change below: **owner 977**. Base: `601207c0`.

No existing assertion or test method was removed. State-token changes preserve the same exact evidence condition. Incomplete ordinary stage evidence still fails the gate. B1 bounds are strengthened to the actual performance requirement. The collection job now requires hashed, pinned test dependencies so both revisions can actually be collected.

## packages/codex-agents/tests/test_s13_budgets.py

### check_b1

Old (`601207c0`, line 60):
```python
test.assertLess(value['register_ms'], 5 * factor)
```
New (line 60):
```python
test.assertLess(value['register_ms'], 5)
```
Reason: owner 977; the performance lane enforces the original 5 ms/total limit without a CI multiplier.

### check_b1

Old (`601207c0`, line 61):
```python
test.assertLess(value['memory_writer_ms'], 5 * factor)
```
New (line 61):
```python
test.assertLess(value['memory_writer_ms'], 5)
```
Reason: owner 977; the performance lane enforces the original 5 ms/total limit without a CI multiplier.

### check_b1

Old (`601207c0`, line 62):
```python
test.assertLess(value['total_ms'], value['limit_ms'] * factor, value)
```
New (line 62):
```python
test.assertLess(value['total_ms'], value['limit_ms'], value)
```
Reason: owner 977; the performance lane enforces the original 5 ms/total limit without a CI multiplier.

## tests/test_assertion_diff.py

### AssertionDiffTests.test_ci_is_a_new_report_only_job_and_codeowners_cover_the_scope

Old (`601207c0`, line 87):
```python
self.assertNotIn('pip install', report)
```
New (line 111):
```python
self.assertIn('python -m pip install --require-hashes -r requirements-test.txt', report)
```
Reason: owner 977; real collection needs the exact hashed test-only dependency installation.

## tests/test_test_framework.py

### MetadataTests.test_a_requirement_passes_only_when_all_checks_passed_and_actually_ran

Old (`601207c0`, line 88):
```python
self.assertNotEqual('passed', self.fw.coverage(doc, outcomes)['TF-5'])
```
New (line 168):
```python
self.assertNotEqual('demonstrated', self.fw.coverage(doc, outcomes)['TF-5'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### MetadataTests.test_a_requirement_passes_only_when_all_checks_passed_and_actually_ran

Old (`601207c0`, line 89):
```python
self.assertEqual('passed', self.fw.coverage(doc, {'one': 'passed', 'two': 'passed'})['TF-5'])
```
New (line 169):
```python
self.assertEqual('demonstrated', self.fw.coverage(doc, {'one': 'passed', 'two': 'passed'})['TF-5'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### MetadataTests.test_a_requirement_passes_only_when_all_checks_passed_and_actually_ran

Old (`601207c0`, line 90):
```python
self.assertEqual('not_run', self.fw.coverage(doc, {})['TF-5'])
```
New (line 170):
```python
self.assertEqual('no_evidence', self.fw.coverage(doc, {})['TF-5'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### ReviewLifecycleTests.test_B6_stage_records_must_share_source_and_layer_plans

Old (`601207c0`, line 562):
```python
self.assertEqual({'TF-5':'passed'}, fw.combine_run_records(records)['requirements'])
```
New (line 642):
```python
self.assertEqual({'TF-5':'demonstrated'}, fw.combine_run_records(records)['requirements'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

## tests/test_test_framework_guards.py

### RunnerIntegrationTests.test_review_C9_executed_expected_failure_and_unexpected_success_do_not_pass_gate

Old (`601207c0`, line 775):
```python
self.assertNotEqual('passed', coverage({'TF-5': {'checks': [name]}}, statuses)['TF-5'])
```
New (line 775):
```python
self.assertNotEqual('demonstrated', coverage({'TF-5': {'checks': [name]}}, statuses)['TF-5'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RunnerIntegrationTests.test_skipped_only_requirement_is_not_a_passing_run

Old (`601207c0`, line 652):
```python
self.assertEqual('skipped', report['requirements']['TF-1'])
```
New (line 652):
```python
self.assertEqual('only_skipped', report['requirements']['TF-1'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RunnerIntegrationTests.test_skipped_only_requirement_is_not_a_passing_run

Old (`601207c0`, line 653):
```python
self.assertIn('proved only by skipped checks here (1): TF-1', output)
```
New (line 653):
```python
self.assertIn('only_skipped requirements (1): TF-1', output)
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RunnerIntegrationTests.test_untagged_test_and_unchecked_requirement_are_reported_without_failure

Old (`601207c0`, line 620):
```python
self.assertEqual(['TF-1'], report['unchecked_requirement_ids'])
```
New (line 620):
```python
self.assertEqual(['TF-1'], report['no_evidence_requirement_ids'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RunnerIntegrationTests.test_untagged_test_and_unchecked_requirement_are_reported_without_failure

Old (`601207c0`, line 621):
```python
self.assertEqual(1, report['unchecked_requirement_count'])
```
New (line 621):
```python
self.assertEqual(1, report['no_evidence_requirement_count'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RunnerIntegrationTests.test_untagged_test_and_unchecked_requirement_are_reported_without_failure

Old (`601207c0`, line 622):
```python
self.assertEqual('Unchecked requirements (1): TF-1', output.splitlines()[-1])
```
New (line 622):
```python
self.assertEqual('no_evidence requirements (1): TF-1', output.splitlines()[-2])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

## tests/test_test_framework_r2.py

### RequirementGateProfiles.test_ci_gate_passes_when_only_soak_checks_are_unrun_and_reports_them

Old (`601207c0`, line 152):
```python
self.assertEqual('passed', report['requirements']['R2'], 'a requirement with no soak link is unaffected')
```
New (line 152):
```python
self.assertEqual('demonstrated', report['requirements']['R2'], 'a requirement with no soak link is unaffected')
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RequirementGateProfiles.test_skipped_does_not_hide_a_check_that_never_ran

Old (`601207c0`, line 174):
```python
self.assertEqual('not_run', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped'})['M'])
```
New (line 174):
```python
self.assertEqual('no_evidence', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped'})['M'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RequirementGateProfiles.test_skipped_does_not_hide_a_check_that_never_ran

Old (`601207c0`, line 176):
```python
self.assertEqual('skipped', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped', 'root:u.b': 'passed'})['M'])
```
New (line 176):
```python
self.assertEqual('only_skipped', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped', 'root:u.b': 'passed'})['M'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RequirementGateProfiles.test_skipped_does_not_hide_a_check_that_never_ran

Old (`601207c0`, line 184):
```python
self.assertEqual('skipped', report['requirements']['M'])
```
New (line 184):
```python
self.assertEqual('only_skipped', report['requirements']['M'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RequirementGateProfiles.test_soak_gate_fails_if_a_soak_check_is_not_run_and_ignores_ci_only_requirements

Old (`601207c0`, line 164):
```python
self.assertEqual({'R1': 'passed', 'R3': 'passed'}, {k: v for k, v in report['requirements'].items() if k != 'P1'})
```
New (line 164):
```python
self.assertEqual({'R1': 'demonstrated', 'R3': 'demonstrated'}, {k: v for k, v in report['requirements'].items() if k != 'P1'})
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

### RoundTwo.test_M4_real_gate_rejects_not_run_failed_and_incomplete_evidence

Old (`601207c0`, line 71):
```python
self.assertEqual({'TF-5':'passed'}, fw.combine_run_records(records)['requirements'])
```
New (line 71):
```python
self.assertEqual({'TF-5':'demonstrated'}, fw.combine_run_records(records)['requirements'])
```
Reason: owner 977; use the explicit evidence state/summary name; preserve the same success, failure, skip or exact-output assertion. Missing ordinary check outcomes still fail the complete-stage gate.

## Requirement links and execution selection

Removed only the unsupported `S13C-1`, `S13C-3`, `TESTSPEED-1..6`, `TESTSPEED2-1` and `TESTSPEED2-3` decorator claims from fourteen behaviour-test modules (seven codex modules and seven root setup modules). Assertions and collected identities are unchanged. `S13C-2` and `E2c-1` stay linked in `test_project_start`; `TESTSPEED2-2` stays linked to the real ledger-lock test with a rationale describing its thread/lock assertions. The removed IDs now have no claimed proof.

Fixtures: the mocked successful combiner report changes `passed` -> `demonstrated` in `test_test_framework_guards`; the mocked skipped gate report changes `skipped` -> `only_skipped` in `test_test_framework_r2`. Their existing exit-code assertions stay unchanged. The source-only git fixture in `test_assertion_diff` gains a neutral collection stub, while a new real-discovery test verifies the collection path. Reason for each: owner 977.

`root:test_assertion_diff` changes unit/unit -> integration/scenario with an explicit resource rationale: its new evidence check starts actual discovery interpreters. Existing pure comparison checks still run in that module. No collected method moved or disappeared. The stage and layer registries are updated; its existing timing entry remains registered. Reason: owner 977.

B1 and its measured slowdown control keep their collected identities and assertions, but carry `@performance`; ordinary runner selection omits them, and the performance stage selects both. Direct unittest still collects all methods.

Existing assertion changes: 20; removed assertions: 0; deleted test methods: 0. Added negative controls and integration checks are listed in STATUS.md.

## Review round 1 (head 8ad5ee13)

Three existing assertion expressions change, all required by this fix brief; none are removed or weakened:

| Test | Old | New | Reason |
|---|---|---|---|
| `test_test_framework.ReviewRunnerPolicyTests.test_review_B5_workflow_has_validated_merge_base_and_no_parent_fallback` | `self.assertIn('needs: [unit, integration, full, pr-e2e]', text)` | `self.assertIn('needs: [unit, integration, full, pr-e2e, release-evidence]', text)` | M2 adds the tag evidence producer to the gate's dependencies, retaining every previous producer. The new CI-stage test also checks its artifact wiring and shared run ID. |
| `test_test_framework_r2.RequirementGateProfiles.test_skipped_does_not_hide_a_check_that_never_ran` | `self.assertEqual('only_skipped', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped', 'root:u.b': 'passed'})['M'])` | `self.assertEqual('partly_skipped', fw.coverage(self.CATALOGUE, {'root:u.a': 'skipped', 'root:u.b': 'passed'})['M'])` | L2 explicitly requests the mixed pass+skip label. New tests prove that normal aggregation still succeeds and release still fails, for both mixed and all-skipped evidence. |
| Same test | `self.assertEqual('only_skipped', report['requirements']['M'])` | `self.assertEqual('partly_skipped', report['requirements']['M'])` | Same L2 change at the combined-report boundary; all-skipped remains `only_skipped`. |

L1 removes only the retired TF-7/TF-24 tags from live tests, preserving their other active tags and all bodies/assertions. The assertion-diff class (including X2's real collection test) now claims active TF-3, whose statement explicitly covers assertion-diff reviewability. Its TF-7 links and the four TF-24 links are removed from the generated catalogue. The isolated discovery fixture's tag changes TF-24 -> TF-1 to match its qualified-import proof. The generator does not resurrect historic retired links from the previous catalogue.
