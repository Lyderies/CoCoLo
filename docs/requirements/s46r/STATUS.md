# S46r status: reviews routed by job type

State: BUILT, green on the named modules. Not reviewed, not installed. Branch fix/rt2-review-task from 2555b3d08 (the
installed 0.8.89 runner and policy). Built by the primary as the named code-writing exception (control project
NATIVE-LAUNCHES.md), so the Claude reserve is not spent on a builder child.

- Requirements: REQUIREMENTS.md (RT2-REVIEW-1..6), tests/requirements/s46r.json. Red run (raw log kept privately in the control project's
  review packet; the publish gate keeps raw logs off product branches): 8 tests: failures=3,
  errors=66, all for the missing feature).
- Code:
  - review_runner.py: `REVIEW_TYPES` (nine read-only job types -> family, operation, complexity, ambiguity, breadth,
    acceptance); the spec now needs `task` {type, risk, reason, prior_findings} (`_task_ok`); `review_task` builds the
    worker task from the type's row and the spec's risk (it was always family security, risk high);
    `verifier_task` names the worker's family and keeps the spec's risk.
  - refusal_steps.py: review_invalid_spec names `task`, its fields and the nine types.
  - routing-policy.json (four research bands, one new verification band; security, high and critical unchanged):
    research exploratory low -> gpt-6.1-sol low / claude-haiku-5-5 medium; research exploratory medium and research
    judgment low/medium -> gpt-6.1-sol medium / claude-sonnet-5-5 medium (were high / sonnet high);
    new risk_candidates.verification.bounded low/medium -> gpt-6-luna high / claude-haiku-5-5 high (the shared
    bounded cell keeps gpt-6.1-sol high / opus high for high and critical).
- Tests: tests/test_review_task_routing.py (new, 10 tests after review round 1; the first status said 8 when there were 9); changed assertions and fixtures in assertions.md.
  The RT-RX-21 golden was regenerated: research and verification at low/medium risk only (42 buckets).
- Checks: named modules (12 modules, 312 tests) OK; metadata_errors []; tests.test_generate_test_metadata OK; ruff
  clean; affected run against 2555b3d08: see below.
- Out of scope, own steps: retired model ids (S46r2, needs a live client probe); the per-run evidence record (S45e).

Known, expected: the version gate (tests.test_upd0888_older_install_bytecode VersionBumpTests, test_runtime_release,
test_s47d_claude VersionRecordTests) fails on the branch alone (runtime files changed,
so the runtime digest no longer equals the published 0.8.89 record). The version moves to 0.8.90 once, when S46r and
fix/usage-last-ten-percent (same base) are combined into one package. Each pinned-version test change is listed then.
Second commit (after the affected run):
- A security_review must be high risk (RT2-REVIEW-1 amended). Below high, its verifier child would fall from opus high to
  sonnet medium. Found while writing the review packet; red-first.
- The red-run log is off the branch: the publish gate test (pg15) flagged it as raw evidence. It is kept in the control
  project's review packet.
- Six more pinned route values are updated (test_routing_judgment; the learning CLI host/records assignment effort). All
  are listed in assertions.md.
- Affected run (tools/heavy-run.sh, 850 units, against 2555b3d08): failures were the version gate (upd0888 VersionBumpTests,
  test_runtime_release, test_s47d_claude version record), test_routing_judgment, test_learning_cli_host,
  test_learning_cli_records and test_publish_gate pg15. All but the version gate now pass as named modules (14 modules).
  The version gate waits for the 0.8.90 bump.

Next: one CoCoLo review of this branch at the reset (after the release queue), then an owner install, then the control
project's specs gain `task` (CLAUDE.md rule 1, decision 1358).

Review round 1 (control project reviews/040-s46r-review-run-20261212-010735: Codex worker pass, Claude verifier
ready-with-corrections, no HIGH). Corrections:
- Gap a (fixed): the verify step now checks that the spec's task builds the same worker task as the one saved at the
  worker step (task.json); otherwise review_task_changed, before any verifier is routed. RT2-REVIEW-3 amended; new test
  test_the_verify_step_refuses_a_task_changed_since_the_worker_step (red first, then green); refusal_steps has its next step.
- Gap c (fixed): test_each_job_type_reaches_its_intended_policy_cell also checks that the router's chosen route object is
  the policy's own cell routes.families[family][shape] (identity), not only the first candidate. Added, nothing removed.
- Gap d (fixed): test count above.
- Gap b (kept, decided requirement): the 'verification' job type is the RT2-REVIEW-5 / D1361 verification.bounded cell
  (deterministic validation). It is for checking named acceptance criteria against supplied test results; a judgment
  review belongs to code_review or confirmation. The spec author picks the type.
- README item 6 (existing, by design): the spec's author (the primary) declares the job type and risk; the runner closes
  impossible combinations (security_review only at high risk, a reason for security/design/high, prior findings for a
  confirmation) but cannot tell whether the declared type is honest. Before S46r every review was forced to
  security/high. Checking declared types against the packet is a 0.5.0 candidate (route-label checks, RT-12 evidence).
Checks after round 1: 11 modules 303 tests OK; tests.test_generate_test_metadata OK (catalogue regenerated twice, identical).

Review round 2 (control reviews/040-s46r-r2-run-20261212-015625): Codex worker not-ready on missing packet context (no
defect shown); Claude verifier ready-with-corrections, nothing HIGH or MEDIUM proven, four LOWs. Both fix rounds are used, so
these are acceptance corrections, followed by an independent CoCoLo decision:
- LOW 1 fixed: the RT2-REVIEW-3 statement in tests/requirements/s46r.json now matches REQUIREMENTS.md (catalogue regenerated).
- LOW 2 kept: the verifier task is built from spec['task'] only after the check proved it builds the identical worker task
  to the saved one, so the two are equal by construction.
- LOW 3 fixed: new test test_a_type_only_or_risk_only_change_is_refused_and_no_verifier_is_routed (type alone, risk alone;
  no CLI call after the worker's). Custody: new test test_a_missing_or_foreign_worker_task_record_refuses_the_verify_step
  (missing -> review_stage_not_ready; not runner-written -> review_stage_not_runner_written; no CLI call). Both guard the
  existing load() custody (pass at once by design).
- LOW 4 kept: route_task passes _candidate the policy's trusted routing evidence refs; review tasks carry
  routing_evidence_refs [], so frozenset() is the same input; the first-candidate check runs through route_task itself.

Independent decision (control reviews/040-s46r-decision-run-20261212-020910): Codex ACCEPT; Claude ready-with-corrections,
two LOWs. (1) Metadata and package runs at the accepted commit: tests.test_generate_test_metadata OK at 1910a659d (run before
its commit) and on package/0890 after the merge; a final affected run on the exact squashed publish candidate follows.
(2) task.json custody: not reachable. A worker step starting again first deletes worker.json, verifier.json and every
stage file including task.json (review_runner.py forget(), CHILD_FILES); a rerun that fails at learning-route therefore
leaves no worker.json, and verify refuses with review_stage_not_ready. ACCEPTED for package 0.8.90.
