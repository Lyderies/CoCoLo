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

Security review 040-0885fast found the gate not ready (H1, H2, H3, M1). Added requirements:

| ID | Observable requirement | Red test (before implementation) |
| --- | --- | --- |
| PG-6 | The secret-bearing `publish-hygiene` scan never executes candidate code: the scanner and `scripts/publish-policy.json` come from a trusted default-branch (or pre-push main) checkout without persisted credentials, candidate commits are fetched as git objects only, and the temporary private-term file is deleted on exit (trap). A candidate's own policy edits cannot narrow the trusted scan. | `test_publish_gate.PublishGateReviewTests.test_pg6_ci_never_runs_candidate_code_with_the_secret` |
| PG-7 | In this repository a missing or empty `AO_IDENTIFIER_DENYLIST` secret fails `publish-hygiene` with a plain message (exit 2), and `--require-denylist` refuses a term list with no terms; fork pull requests and fork repositories scan the general patterns only and say so. | `test_publish_gate.PublishGateReviewTests.test_pg7_missing_secret_fails_in_repo_and_forks_say_general_only` |
| PG-8 | `--range` also scans commit messages, author and committer names and emails, an annotated tag's message and tagger at the head, and published ref names (`--ref`; the pre-push hook passes each remote ref, CI the PR head ref or pushed ref), without echoing values. The pre-push hook is the pre-publication gate; CONTRIBUTING says a post-push CI scan cannot undo disclosure and that the owner's ruleset requiring `publish-hygiene` blocks merges to main. | `test_publish_gate.PublishGateReviewTests.test_pg8_commit_messages_identities_and_ref_names_are_scanned`, `test_pg8_hook_blocks_private_ref_names_and_docs_name_the_gate` |
| PG-9 | In files already matching a raw-evidence path (the legacy files), added lines matching the policy's `forbidden_added_lines` (absolute home or machine temp paths, including placeholder accounts, and test-run transcript lines) are refused as `raw-evidence`; deletions and such lines in ordinary summaries are not. | `test_publish_gate.PublishGateReviewTests.test_pg9_raw_evidence_lines_added_to_legacy_files_are_refused` |
