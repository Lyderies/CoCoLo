# Goal evidence (owner 993)

Base: fix/goal-evidence, 601207c0 (0.8.83). No commit or install authorized.

Requirements loaded: control-folder BUILDER-RULES-0.4.0.md;
PROCESS-0.4.0-builds.md including Memory and load; DESIGN-0.4.0-goal-loop.md
§3 iteration 6 (evidence of each check's kind), GL-11 and GL-21;
LIFECYCLE-0.4.0-PLAN.md §3; reviews/040-lifecycle/CHALLENGE-*.md.
Repo authority: docs/requirements/s36d/assertions.md §2/§3 cites the same
kind-specific evidence rule; records-upgrade.md requires kind matching for DONE.
No contrary requirement found.

GOAL-EVIDENCE-LIVE: live checks require a linked live evidence record; test_green
alone is insufficient. Preserve the stale-collector digest block.
GOAL-EVIDENCE-CAP: PROCESS §8 permits at most two fix rounds, with remaining HIGH
findings referred to the owner. Cap automatic review fixes per step at two,
durably and with a plain owner block; other steps continue.

Decision: fixed review-fix policy of two, separate from the validated
review_round_limit setting (default three reviews). Initial review plus two
confirmations can be three reviews; the existing alarm stays unchanged.

State: original implementation and round 1 corrections complete, validated on
fix/goal-evidence at 63b9138c. No install, push, merge, or commit performed.

## Requirement citations

- Control DESIGN-0.4.0-goal-loop.md §3 iteration 6, lines 88–89:
  "every check has evidence of its kind"; GL-11 lines 210–211 requires
  evidence-only DONE. Repo docs/requirements/s36d/assertions.md §2/§3 cites
  exactly these requirements, and records-upgrade.md line 42 says
  "Kind must match to derive DONE." No requirement authorizes test_green
  as a substitute for a live record.
- Control DESIGN §6 / GL-21 lines 228–229: stale collector digests block
  live checks. The digest guard is unchanged and the new live regression
  verifies it with actual live-kind evidence already present.
- Control PROCESS-0.4.0-builds.md §8: "At most 2 fix rounds" and a HIGH
  remaining after round two "blocks the merge and goes to the owner."
  LIFECYCLE §3 and CHALLENGE-astra points 17/18 identify these exact defects
  and distinguish review alarms from fix-round enforcement.

## Implementation and compatibility

Only live-kind evidence satisfies live checks. Old test_green records remain
readable and linked; no kind was removed from record acceptance.
The engine reserves each automatic review-fix round in the same transaction
that queues it. Optional step review_fix_rounds and evidence fix_unit links
survive restart, compaction, backup, restore, and upgrade. Legacy records
without them seed the count from existing fix units, including individual
summaries whose old compaction discarded fixes_evidence. No schema version,
closed vocabulary, collector operation, or user-setting validation changed.

After two rounds, remaining findings put the step in BLOCKED with a plain
review_fix_reason, durable alert/log, and an existing design_choice owner
question. Independent steps continue. If the ask-list, ten-question cap, or
five-block cap prevents attaching that question, the blocked state and reason
persist and the engine retries when room is available. Answering records the
owner decision and clears its block without queuing another automatic fix for
those findings. Further new findings require another owner decision.

## Evidence

- live-red.log: test_green alone produced DONE rather than RUNNING, 0.060 s.
- cap-red.log: third findings produced three fixes rather than two, 0.088 s.
- compatibility-red.log caught legacy summarized fix replay; fixed by matching
  unlinked summaries to historical findings in stored order.
- Final test_s36d_goal_engine.log: 42 tests, 1.871 s (1.976 s process time),
  including all five new GoalEvidence regressions. Existing test class ASTs
  compared with HEAD are byte-for-byte equivalent as ASTs; assertions.md
  records no changed or removed existing assertion.
- validation-summary.json / test-results.json: 21 named modules, 474 tests,
  all final exits zero; final module process times total 71.115 s. Modules ran
  one process at a time with the brief's Python, PYTHONPATH, TMPDIR and Podman
  skip. Includes all goal loop modules, goal ledger/core/settings, all modules
  importing runner_archive, health_spiral/health_holds, and required count
  audits (s14g_hold_queries, lifetime_cap_guard, root test_test_framework,
  test_s33d_terminal_release, test_generate_test_metadata).
- metadata-proof.json / metadata-proof.log: named parallel_tests runner,
  --jobs 1; 42 tests in 2.284 s, metadata_errors=[], both new requirements
  passed. Including this repeat, final validation process times total 73.399 s.
- Catalogue generated twice, cmp byte-identical; catalogue.sha256:
  6e6ef13bb3ca7f01bcbd7fdea399f48cba5fd9a8fc7dfe28ddd15ef2b29fbed0.
- ruff check . clean with pinned lint venv; git diff --check clean.

Named-module scope follows the brief; no heavy --affected or full run launched.
All launched commands and test workers completed; no owned run remains in
flight. Machine-wide orphan inspection was unavailable in the sandbox:
ps returned "operation not permitted" and pgrep could not get the process list.
No process was killed and no live service was touched.

## Fix round 1 (owner 993)

Merge bar: fix the MED on GOAL-EVIDENCE-CAP and both LOWs requested in the brief;
no HIGH findings. Existing tests and assertions remain unchanged.
Rules reloaded from the control worktree: BUILDER-RULES-0.4.0.md and
PROCESS-0.4.0-builds.md, including Memory and load. Work stays in this worktree;
the brief's no-commit and sequential named-module scope take precedence.

- MED: count review fixes identified by fixes_evidence or review_fix. For old
  untagged summaries, exclude escalated_check. New fix units carry an explicit
  true/false review_fix marker; compaction preserves that marker, fixes_evidence,
  and escalated_check so proposed/check fixes cannot consume later review rounds.
  Legacy summary matching cannot steal a summary linked to different findings.
- LOW (DONE): skip DONE only for findings. A ready cross-provider review still
  queues its merge unit on a DONE step, as before the original goal-evidence work.
- LOW (full block cap): persist review_fix_reason independently of allocating a
  block, including recovery of an old owner block missing its reason. The block
  rechecker retains BLOCKED while that reason is pending; only the matching owner
  answer clears the reason. Clearing unrelated external holds cannot release it.

Red: round1-red.log records seven expected regression failures in 12 tests
(0.278 s unittest, 0.351 s process). The new DONE test setup was corrected to
provide required test evidence before recording this red run; no old assertion
was edited. The other five original GoalEvidence tests passed during red.

Validation complete. round1-results.json records each process and elapsed
seconds; round1-*.log holds module output. All 21 named modules passed, 481 tests
in 65.238 s total process time (round1-summary.json). The engine module passed
49 tests in 1.856 s unittest / 1.926 s process; lifetime_cap_guard passed 7 tests
in 0.838 s process. Includes all original goal modules, goal record/archive
consumers and required count audits; see the manifest for the complete list.
Each ran one process at a time with the requested Python, PYTHONPATH, TMPDIR and
Podman skip. No heavy or full run was started.

Catalogue generated twice byte-identically, SHA-256
03756ced070416564fb47055ae3494e071db2bf626669f428b6dfc79cd35f055
(round1-catalogue.sha256). Direct parallel_tests.metadata() validation reports
metadata_errors=[] in 13.220 s (round1-metadata.json); no additional tests were
launched for this inventory check. No new module or requirement ID was introduced.
All 46 pre-existing test/helper methods match HEAD as ASTs. Pinned
~/Code/temp/cocolo-lintvenv/bin/ruff check . passed; git diff --check passed.

All launched test, generator, and metadata subprocesses completed and all tool
sessions closed. No owned command remains in flight; no commit, install, push,
merge or live-service operation was performed. Machine-wide process inspection
is sandbox-denied (ps: operation not permitted), so global orphan state could not
be inspected. No process was killed. Branch/head remain fix/goal-evidence at
63b9138c.

## Raw evidence removed (decision 1017)

51 raw evidence file(s) were kept in this folder (2026-12-04): cap-red.log, compatibility-red.log, engine-green.log, lifetime-red.log, live-red.log, metadata-proof.log, regressions-green.log, round1-red.log, round1-test_core_api_goal.log, round1-test_generate_test_metadata.log, round1-test_goal_ledger.log, round1-test_health_holds.log, round1-test_lifetime_cap_guard.log, round1-test_orch_16_goal.log, round1-test_orch_16_goal_caps.log, round1-test_orch_16_goal_outbox.log, round1-test_s14g_hold_queries.log, round1-test_s32_runner.log, round1-test_s32_runner_records.log, round1-test_s33d_terminal_release.log, round1-test_s33g_check_client.log, round1-test_s33h_settings.log, round1-test_s35_health_spiral.log, round1-test_s36b_goal_log_bounds.log, round1-test_s36b_goal_records.log, round1-test_s36d_goal_engine.log, round1-test_s36e_goal_runner.log, round1-test_s36f_goal_ledger.log, round1-test_test_framework.log, ruff.log, test_core_api_goal.log, test_generate_test_metadata.log, test_goal_ledger.log, test_health_holds.log, test_lifetime_cap_guard.log, test_orch_16_goal.log, test_orch_16_goal_caps.log, test_orch_16_goal_outbox.log, test_s14g_hold_queries.log, test_s32_runner.log, test_s32_runner_records.log, test_s33d_terminal_release.log, test_s33g_check_client.log, test_s33h_settings.log, test_s35_health_spiral.log, test_s36b_goal_log_bounds.log, test_s36b_goal_records.log, test_s36d_goal_engine.log, test_s36e_goal_runner.log, test_s36f_goal_ledger.log, test_test_framework.log. They held raw test output (red and green runs), timings and affected-test selections for this unit; the results they showed are stated in this unit's other documents. The raw logs are kept privately by the owner and are no longer in the public repository.
