# Publish gate requirements

Owner decision 1017 items 4 and 5; AUDIT finding A1. Path C (security).
Base: cleaned public 0.8.84. Worktree: `~/Code/temp/cocolo-pubgate`, branch `fix/publish-gate`.
No commits, pushes, installs or ruleset changes in this unit.

| ID | Observable requirement | Red test (before implementation) |
| --- | --- | --- |
| PG-1 | `check_identifiers.py --range BASE..HEAD` scans added lines in every commit, including intermediate commits later cleaned and merge resolutions; reuses scan_text, allowlists and private terms. Findings name commit, safe file and category without values; findings exit 1, unlistable or incomplete ranges exit 2. | `test_publish_gate.PublishGateTests.test_pg1_intermediate_commit_is_scanned_without_values` and range refusal/merge/allowlist tests |
| PG-2 | CI job `publish-hygiene` checks the PR base SHA through head SHA, or the pushed before/after range, with fetch-depth 0. It is a required-check candidate; only the owner changes rulesets. | `test_ci_stages.CiStageTests.test_pg2_publish_hygiene_scans_full_event_range` |
| PG-3 | Executable `.githooks/pre-push` scans each updated ref's new commits; any finding or refusal blocks the push, including new refs; deletions have no new commits. | `test_publish_gate.PublishGateTests.test_pg3_hook_scans_all_refs_and_blocks_intermediate_leak` and new-ref/deletion/refusal tests |
| PG-4 | `scripts/publish-policy.json` forbids added raw docs run timings, requirement logs and red/green/run transcripts. Existing tracked matches are enumerated for later cleanup, not deleted or exempted on re-addition. Runner and builder guidance stores raw evidence outside the repo; only short scrubbed summaries are committed. | `test_publish_gate.PublishGateTests.test_pg4_policy_blocks_raw_additions_even_if_later_removed` and exception/guidance tests |
| PG-5 | Pre-commit still scans staged bytes and identity; CONTRIBUTING documents installation and behavior of both hooks. | `test_publish_gate.PublishGateTests.test_pg5_both_hooks_documented_and_precommit_still_blocks` |
