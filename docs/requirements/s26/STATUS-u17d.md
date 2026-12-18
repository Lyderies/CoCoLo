# Workspace checks and regression classifications

The historical never-red test cannot be identified. The original log is absent, and the replay of all 13 committed
original methods does not support the historical 12/13 claim. No name or historical test ordering is inferred.
The following ledger classifies **every fix1 red method**, not individual subtest failures. Behavioural means a
real filesystem fixture accepted/exposed by the earlier implementation; reconstructed/mock means limits, internal
hooks, API structure, or fake probe output supply part of the counterfactual. No import/API error counts as red.

| Method | Red classification | Evidence and qualification |
| --- | --- | --- |
| `test_planted_gitdirs_require_repository_backlink_identity` | behavioural | Initial red: real sibling/other-project/forged links accepted; outside-base already refused. |
| `test_writable_workspace_keeps_all_git_directories_read_only` | behavioural | Initial red: real layout lacks the required read-only mounts in fake-engine argv. |
| `test_nested_module_worktree_backlinks_are_hidden` | behavioural | Initial red: two host-path files visible in the longest-cover child view. |
| `test_symlink_targets_cannot_reveal_host_paths` | behavioural | Initial red: real absolute/escaping symbolic links accepted. |
| `test_symlinked_worktree_registrations_refuse` | behavioural | Alias red: real worktrees symlink accepted. |
| `test_backlink_rejects_replaced_workspace_git_file_inode` | reconstructed/mock | Identity red: real inode replacement injected at the internal _read_link hook. |
| `test_link_reads_and_realpaths_share_an_operation_budget` | reconstructed/mock | Initial/identity reds inject WALK_LIMITS via SimpleNamespace; original 20-operation fixture was non-discriminating. R2 replaces it and separately kills missing-read and missing-resolve charge mutants. |
| `test_link_file_bytes_have_an_aggregate_budget` | reconstructed/mock | Initial red injects a 10-byte WALK_LIMITS SimpleNamespace. |
| `test_elapsed_walk_deadline_refuses_plainly` | reconstructed/mock | Initial/deadline reds inject limits and a synthetic monotonic clock advanced by scandir. |
| `test_mask_cap_stops_during_traversal` | reconstructed/mock | Initial red injects cap 2 and spies on _read_link: ten reads exceeded the required three. |
| `test_read_only_mount_cap_stops_during_walk` | reconstructed/mock | Bind-cap red injects caps 2/10. |
| `test_docker_and_gitconfig_remain_credential_exclusions` | behavioural | Initial red: two real forbidden entries accepted. |
| `test_default_deep_walk_refuses_without_new_budget_api` | behavioural | Base red: real 66-level tree accepted at 24147595, no replacement budget API. |
| `test_tmpfs_masks_read_back_read_only_before_gate` | reconstructed/mock | Initial red uses fake probe output with an absent/false read-only observation. |
| `test_directory_walk_uses_descriptors_instead_of_reopening_paths` | reconstructed/mock | Initial red asserts scandir argument type through a spy; this is a structural pin, not a demonstrated race. |
| `test_walk_refuses_a_directory_replaced_at_open` | reconstructed/mock | Reopen red uses a dir_fd os.open hook that never fires on the old pathname walk; not a behavioural old-code race reproduction. |

Count reconciliation: the initial run had 12 methods: 11 red methods, 15 assertion failures (including subtests),
and one passing depth method. Four distinct later additions were inode identity, symlink alias, bind cap and
open-time replacement. The depth method then failed on pre-U17d code: **11 + 4 + 1 = 16 distinct methods**.
The operation and deadline reruns repeat already counted methods. Classification totals: 7 behavioural and
9 reconstructed/mock. The original 13-method replay is a separate audit (12 failing assertions/subtests plus
