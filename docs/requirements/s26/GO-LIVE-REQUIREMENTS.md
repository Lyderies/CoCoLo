# S26 go-live: amended requirements (draft, revision 2)

Status: DRAFT, documentation only (no code change). Base: batch/0887 `10e556ca`. Written 2026-12-05.

Revision 2 follows the CoCoLo review `reviews/040-s26-golive-req-review-run-20261205-162935`. The worker rated revision 1
not ready; the verifier rated it ready with corrections, and the verifier is followed where the two differ. Revision 2
adds:

- the BLK-2 login-read refusal;
- a disposition for every custody residual;
- immutable-input, helper-provenance and host-helper requirements;
- stronger acceptance cases and named live probes;
- a separate review proof class;
- split build units with their decision prerequisites;
- owner recommendations for OD-1 to OD-4.

This file amends [requirements.md](requirements.md) for the combined S26 go-live unit. The existing S26-DISPATCH,
S26-GONE, S26-ORPHAN, S26-REFUSAL and S26-OFF requirements still hold. Two decisions make the amendment necessary:

- Owner decision 1048 A: runner children run ONLY inside S26 containers.
- Decision 1078: the S32 runner is off in 0.8.87 until go-live.

Decision 1060 adds a consequence: A4T-1 (owner records out of a child's reach) is met only when every model child path
is contained while runner sessions exist. Decision 1085 then turned the open items of the last A4T-1 design round into
the opening requirements of this unit.

## Sources (short names used below)

| Short | Source |
|---|---|
| BLK-n | `docs/requirements/s26/GO-LIVE-BLOCKERS.md`, item n (S26 review `reviews/040-s26-review-run-20261205-093608`) |
| CUS-n | `docs/requirements/a4t-custody/GO-LIVE-INPUT.md`, open finding n; CUS-E1/E2 are its "earlier verifier items" (A4-T refusal, `reviews/040-a4t-r2-confirm-run-20261205-134850`) |
| CH-n | `DESIGN-0.4.0-a4t1-container.md` (control repo), choice n |
| W:x / V:x | A4T-1 design round 2 worker / verifier, criterion x (`reviews/040-a4t1-design-r2b-run-20261205-152608`) |
| RW:x / RV:x | review of revision 1 of this file, worker / verifier, criterion x (`reviews/040-s26-golive-req-review-run-20261205-162935`) |
| S26-x | the existing requirement in `requirements.md` |

Each requirement has a proof class:

- **unit**: injected engines and fakes, in a module test.
- **integration**: several real components (real bridge, adapter, ledger, journal or login store) with a fake engine.
- **live**: real podman, the COCOLO VM, Mac and Linux. These run only at go-live. A `probe:` name is a step of the
  primary probe, which keeps the S26 rules: disposable state, no sign-in, no owner project. An `owner-live:` name is a
  step the owner runs with real sign-ins, separate from the probe.
- **review**: a recorded review or approval artifact, not a test.

Rows marked "+ live" name their own live step. The test names are proposals. A builder may adjust a name but must keep
its meaning, and must show each test red before writing the code.

## A. Scope and activation

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-SCOPE-1 | While any runner session exists, every model child path is either contained or refused with a plain reason. This covers runner, restricted, bridge, gate, observation and billing. No path silently falls back to native. The read-only S26 acceptance alone does NOT satisfy this. | W:consistency; CH-8, CH-11; D1060 | unit + live | `test_golive_scope.test_every_model_child_path_is_contained_or_refused_while_a_runner_session_exists`; `probe: no-native-model-process-during-runner-session` |
| GL-SCOPE-2 | Billing (C5, S27b) follows OD-4. It is either contained, or unavailable while runner sessions exist. | W:consistency | unit | `test_golive_scope.test_billing_probe_follows_od4_while_a_runner_session_exists` |
| GL-ACT-1 | Every go-live gate is an `ACTIVATION_BLOCKERS` entry and refuses before any machine, state or engine access. A gate closes only through a reviewed change that carries its evidence, never through a flag. New runner gates are added: `runner_write_profile`, `runner_store`, `independent_deadline`, `runner_transport` and `login_confidentiality`. | S26-OFF; BLK fixed list; W:consistency | unit | `test_s26_container_dispatch.test_each_open_ipc_blocker_refuses_activation_before_state_or_engine_access` (extended); `test_golive_activation.test_runner_gates_are_activation_blockers_in_code` |
| GL-ACT-2 | The explicit `settings=` seam of `launcher_for` cannot reach any production or runner route. Only tests and the primary probe pass it. | BLK fixed list; W:consistency; CH-11 | unit | `test_s26_container_dispatch.test_r1_production_launcher_call_never_passes_explicit_settings` (extended to runner modules) |
| GL-ACT-3 | The runner stays off (RUNNER-OFF-1) until every GL gate is closed. Turning it on is the same reviewed change that removes the last runner gate. | D1078 | unit | `test_audit_a4r_runner.RunnerOff` (kept); `test_golive_activation.test_runner_start_refuses_while_any_runner_gate_is_open` |

## B. Identity and logins

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-ID-1 | The selected CoCoLo login is bound to the admitted account identity, and so are its before and after observations. A mismatch before launch is refused before registration, with no slot or capacity taken. A mismatch in the after observation settles the run as identity-mismatch: it is never counted against the admitted account, and the owner is alerted. | BLK-1 (HIGH) | unit + live | `test_golive_identity.test_mismatched_login_identity_is_refused_before_registration`; `test_before_observation_bound_to_admitted_identity`; `test_after_observation_mismatch_settles_as_identity_mismatch`; `owner-live: identity-binding-both-providers` |
| GL-ID-2 | A child cannot change the login writer markers that enforce S20-6. The markers live outside every mount the child can write. | V:remaining-paths (carry-over) | integration + live | `test_golive_identity.test_child_mounts_never_include_writer_markers`; `probe: marker-write-refused` |
| GL-ID-3 | A runner session holds its provider's login writer for its whole life. Other contained work moves to the other provider ONLY when its task allows it (OD-3). The selected writer is reserved without blocking before any capacity is taken, and this includes a cross-provider hand-off (`next_*`). In every other case the answer is a bounded, plain retry or refusal: no native fallback and no silent substitution. | CH-10; W:choices, W:consistency; V:consistency | unit | `test_golive_routing.test_both_writers_busy_refuses_plainly`; `test_provider_specific_task_is_never_rerouted`; `test_cross_provider_handoff_reserves_the_new_writer_before_capacity` |
| GL-ID-4 | A login whose writer marker could not be recovered (skipped and noted since S26 round 1) shows a plain owner reconciliation step in status, and is never guessed away. | BLK-13 | unit | `test_golive_identity_markers.test_skipped_marker_shows_owner_reconciliation_step` |
| GL-ID-5 | A claim that was sent and then denied, with no dispatch, releases its login admission reservation. | BLK-9 | unit | `test_golive_identity.test_denied_claim_without_dispatch_releases_the_login_reservation` |

## C. Containment boundary

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-CON-1 | From inside the container the child cannot read any of the following: state and secret descendants (S20 LOW-B); siblings of the mount root `control.parent` (raw answers, other runs, signed claim data); the runner store. | BLK-2; CH-1 | unit + live | `test_golive_mounts.test_mount_plan_refuses_store_state_and_scratch_siblings`; `probe: state-scratch-store-reads-refused` |
| GL-CON-11 | **Login confidentiality (HIGH).** A child's tools (shell, file reads, any subprocess the model starts) cannot read the selected login's authentication material, yet the provider can still authenticate. In U0 the primary picks and records the mechanism and proves it live. Options include: auth injected by the host-side egress proxy so the token never enters the container; a credential broker reachable only by the provider process; or a provider tool sandbox that provably denies the login path. Mounting the login readable to the child's tools does not meet this. | BLK-2 (selected-login read); RW:coverage HIGH; RV:coverage (1) | unit + live | `test_golive_logins.test_child_tool_environment_has_no_login_material_path_or_variable`; `probe: proxy-admin-unreachable`; `probe: login-read-refused-from-child-tool` (both providers, read attempts from a tool subprocess) |
| GL-CON-2 | S20 LOW-C: proxy read-back and reuse trust is complete. | BLK-2 | unit + live | `test_golive_network.test_proxy_reuse_requires_verified_read_back`; `test_tampered_proxy_state_is_never_reused`; `probe: proxy-read-back` |
| GL-CON-3 | S20 LOW-D, with acceptance cases stated here: (a) environment variables that podman adds are read back and refused unless allowlisted; (b) workspace traversal is bounded in depth, entries and bytes, with a plain refusal past the bound; (c) an ordinary repository (a `.git` directory, submodules, a linked worktree) is mounted read-only with no host path leak. docs/requirements/s20.md (decisions 501 and 502) stays the authority; any case added there is added here too. | BLK-4; RW:proofs, RV:proofs | unit | `test_golive_s20d.test_podman_added_environment_is_read_back_and_refused`; `test_workspace_traversal_bound_refuses_plainly`; `test_ordinary_repository_layouts_mount_read_only` |
| GL-CON-4 | There is no second owner channel. The child gains no owner authority through: bridge argv entries outside the workspace (MCP and settings paths); inherited file descriptors; engine and podman sockets; MCP configuration; CoCoLo credential or endpoint variables; the network. | BLK-2; W:remaining-paths | unit + live | `test_golive_mounts.test_unmapped_bridge_paths_are_refused`; `test_golive_channels.test_no_descriptor_beyond_stdio_is_inherited`; `test_cocolo_credential_and_endpoint_variables_absent_in_container_env`; `probe: socket-mcp-fd-refused` |
| GL-CON-5 | Login material never appears in a recorded result from the contained Codex or Claude paths (result scrubbing). | BLK-2 | integration | `test_golive_results.test_contained_results_scrub_login_material` (fails when scrubbing is removed) |
| GL-CON-6 | Egress to a host that is not allowlisted is refused: a real rejection, not just network attachment. | BLK-2, BLK-10 | live | `probe: forbidden-egress-rejected` |
| GL-CON-7a | The Choice 6 seccomp profile security review is recorded. | BLK-5 | review | `review: choice6-seccomp` (recorded artifact with profile digest) |
| GL-CON-7b | The nested Codex sandbox works inside the container, read-only AND workspace-write. | BLK-5; CH live list | live | `probe: nested-sandbox-read-only`, `probe: nested-sandbox-workspace-write` |
| GL-CON-8 | The production image is the owner-approved digest built from the reviewed recipe. | BLK-6 | review + live | `review: owner-image-approval`; `probe: reviewed-image-digest` |
| GL-CON-9 | S29a limits enforcement (memory, pids, cpu, init, deadline) is accepted on both platforms. | BLK-7 | live | S29a suite on real engines |
| GL-CON-10 | The VM share layout is settled for every share: workspace, bridge scratch, logins and egress records. The VM shares exactly one root on a Mac. The provider must be able to authenticate (by the GL-CON-11 mechanism), while the state root and runner store are never shared. The chosen layout (for example a separately staged login or scratch share) is proven. | BLK-3; V:consistency (Mac); RV:coverage (BLK-3 shares) | unit + live | `test_golive_mounts.test_share_plan_covers_scratch_logins_egress_and_never_state_or_store`; `probe: vm-shares` |

## D. Runner records, inputs and authority (A4T-1)

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-STORE-1 | The runner store sits at `<owner state>/projects/<project id>/runner/`, resolved from the host project registry and never from a pointer the project writes. Its five parts: (a) the complete round-1 record inventory, including the sibling launch journal and network authority records, moves out of the child's reach; (b) the mount plan refuses any share that includes the store, its siblings or an ancestor (canonical path plus inode), checked against the engine's actual mount table; (c) an incomplete engine or VM inspection refuses; (d) every consumer uses one shared lock protocol; (e) write anchors are fixed, so an out-of-anchor directory never silently becomes its own anchor. | CH-1; W:choices; W:ready stage 2; RV:coverage (b) | unit + live | `test_golive_store.test_forged_project_pointer_is_ignored`; `test_store_sibling_ancestor_or_alias_mount_is_refused`; `test_incomplete_engine_inspection_refuses`; `test_every_consumer_takes_the_shared_lock`; `test_out_of_anchor_directory_is_refused`; `test_record_inventory_includes_sibling_journal_and_network_records`; `probe: runner-records-unreachable` |
| GL-STORE-2 | The policy file follows OD-1, so a child cannot raise caps. Every numeric cap is type-checked and bounded: session and daily budget, hand-offs, crash restarts and hard tokens. | V:remaining-paths | unit | `test_golive_store.test_policy_from_child_writable_location_is_refused`; `test_non_numeric_or_out_of_range_caps_are_rejected` |
| GL-STORE-3 | Every owner CLI route finds the store from the registry with no `--state-root`. This covers say, stop, pause, status, record, handoff-get, resume, handoff-now, release-custody and lifetime setup. A hand-written `.orch/STOP`, `PAUSE` or `inbox.jsonl` gets a plain warning that names the command to use. A tombstone README stays after migration. | CH-12; W:choices | unit | `test_golive_owner_cli.test_every_owner_route_resolves_the_registry_store`; `test_handwritten_control_files_warn_plainly`; `test_tombstone_readme_is_written_and_kept` |
| GL-STORE-4 | Migration works as follows: fence; prove custody from independent evidence (parsed legacy records are not proof); archive every legacy file byte for byte outside the project; reconcile; then a versioned registry switch. Migration holds when the evidence is insufficient. A legacy answer or lifetime request is never automatically promoted or replayed. STOP and PAUSE survive, and the coordination locks (MERGE_LOCK, WIDE_PASS_LOCK, INSTALL_LOCK) stay in the project. Startup never clears STOP silently. | CH-5; W:choices, W:remaining-paths | integration | `test_golive_migration.test_interrupted_migration_keeps_one_authority_and_bytes`; `test_migrated_lifetime_request_is_never_replayed`; `test_insufficient_custody_evidence_holds_migration`; `test_stop_and_pause_survive_migration_and_startup`; `test_coordination_locks_stay_in_project` |
| GL-STORE-5 | The contained orchestrator gets a child-scoped exchange only. Its schema is closed: notes, questions, goal proposals, phase hints and dispatch REQUESTS. Each accepted request is bound to the current project, session and request, and keeps the child's provenance. Owner actions exist only on the host CLI. A dispatch request becomes a contained dispatch under the usual gates, within OD-2's scope. | CH-8; W:choices; V:choices | unit | `test_golive_exchange.test_forged_owner_fields_and_stale_requests_are_refused`; `test_dispatch_request_scope_follows_od2` |
| GL-STORE-6 | The contained orchestrator always carries the COCOLO_CHILD_SESSION marker. It is treated as an untrusted child, and primary-host commands are refused from inside the container. | V:remaining-paths | unit + live | `test_golive_exchange.test_contained_orchestrator_carries_child_marker_and_primary_commands_refuse`; `probe: primary-command-refused-in-container` |
| GL-STORE-7 | Child-reported usage can only RAISE recorded spend. It cannot: lower spend (a lower `total_cost_usd`); clear an established hold; advance a trusted reset epoch; replace window state; establish trusted measurement. Duplicate, stale and cross-session events have no authority effect. Missing measurement keeps RT-19j unchanged, and docs never call these caps measured spending enforcement. | CH-6; W:choices, W:remaining-paths; V:remaining-paths | unit | `test_golive_accounting.test_decreasing_or_nonfinite_cost_never_lowers_spend`; `test_forged_window_never_resets_a_hold`; `test_replayed_or_cross_session_turn_has_no_effect` |
| GL-STORE-8 | Size and time bounds: handoff 10,000 bytes; helper output 64 KiB and 15 s; event line 64 KiB; queue 1 MiB; exchange quotas. Owner stop and status stay responsive when a quota is exhausted. | CH-6; W:ready stage 6 | unit | `test_golive_exchange.test_floods_and_oversized_inputs_are_bounded_and_owner_stop_still_works` |
| GL-STORE-11 | Immutable imports. Every input the host reads from the child-writable side is snapshotted before use. The import refuses all of: symlink or parent replacement; hardlinks; FIFOs and other non-regular files; a file that grows or changes during the read; malformed or over-deep JSON. | W:choices (CH-3 subject), W:ready stage 6; RW:coverage MED | unit | `test_golive_imports.test_symlink_or_parent_swap_is_refused`; `test_hardlink_and_fifo_are_refused`; `test_growing_file_is_refused`; `test_malformed_or_deep_json_is_refused` |
| GL-STORE-12 | Helper provenance. The attach helper and every installed helper are selected from a fixed installed path with a recorded digest, never from a path the project or child can influence. | W:choices (CH-3); RW:coverage MED | unit | `test_golive_helpers.test_helper_selection_is_fixed_installed_and_digest_checked` |
| GL-STORE-13 | Host helpers never execute child-writable content. Helpers that read the child-writable project (`children_check` and the like) either run inside the container or read only through GL-STORE-11 imports. Their bodies are reviewed. | V:remaining-paths (carry-over); RV:coverage (a) | unit + review | `test_golive_helpers.test_children_check_never_executes_project_content`; `review: host-helper-bodies` |
| GL-STORE-9 | Host git never runs in the child-writable workspace. This applies to both call sites (the `runner.py` snapshot and the `runner_records` git call). Git runs in the container, or through a config-proof reader with its own evidence. | CH-7; W:choices; V:choices | unit | `test_golive_git.test_planted_fsmonitor_hook_and_redirected_git_never_execute_on_host` |
| GL-STORE-10 | A child-created coordination or Git marker that blocks safe points is reported with its exact name. Owner stop and status work regardless of safe-point progress. | W:remaining-paths | unit | `test_golive_owner_cli.test_planted_lock_is_named_and_stop_still_works` |

## E. Launch structure and transport

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-LAUNCH-1 | `runner-write` is a separate S26 profile with a writable workspace; everything else matches the read-only profile. The read-only dispatch guards (`read_only_config` and its callers) are unchanged. | CH-2; W:choices | unit | `test_golive_profiles.test_read_only_dispatch_still_refuses_writable_config`; `test_runner_write_profile_is_the_only_writable_route` |
| GL-LAUNCH-2 | Native refusal is structural. A provider starts only through a sealed launch object that `ContainerLauncher.start` alone consumes. Every model path is covered, including the host `codex --version` diagnostic (which moves into the image), the observation `codex app-server` path and the gate path. The refusal is terminal, with its own plain reason, and never counts as a failed start. | CH-11; W:choices; V:remaining-paths | unit | `test_golive_profiles.test_no_provider_executable_is_spawned_on_host_on_any_path` (subprocess, os.exec*, posix_spawn sentinels; one case per path) |
| GL-LAUNCH-3 | Per-turn transport is named in U0 and built. It is one of: a long-lived container with a bounded, cancellable interactive stdin attach; one container per turn; or `podman exec`. The Codex session state persists across turns even though HOME is tmpfs. | V:choices (HIGH) | unit + live | `test_golive_transport.test_multi_turn_delivery_through_the_container`; `test_blocked_stdin_is_cancelled`; `owner-live: codex-resume-across-turns-with-tmpfs-home` (real provider; a fake engine cannot prove it) |
| GL-LAUNCH-4 | A runner session is rotated or handed off before its container deadline (`MAX_TIMEOUT_SECONDS`, 7 days, fixed at create). A deadline kill is never counted as a crash. | V:choices | unit | `test_golive_transport.test_session_crossing_the_container_deadline_is_rotated_not_counted_as_a_crash` |

## F. Custody, deadline and cleanup

| ID | Requirement | Source | Proof | Acceptance |
|---|---|---|---|---|
| GL-CUS-1 | Composite custody uses one journal: the S26 launch journal, extended with the runner kind. Gone requires BOTH domains. The container domain is: intent before create; id and cgroup recorded before task delivery; one labelled stop; death proof. The other is the host-helper domain. Unknown on either side blocks a successor or a lease release. In the container domain the container's own process set is custody; pid-identity bookkeeping never decides it. | CH-4; CUS-1, CUS-2; W:ready stage 5 | integration | `test_golive_custody.test_crash_at_each_boundary_with_domains_varied_independently` |
| GL-CUS-2 | No task is delivered without a verified independent deadline: either the engine `--timeout` is applied, or the watchdog is configured and alive. Otherwise runner admission is refused. When death cannot be proven, crash recovery keeps login and network custody. | W:choices (HIGH), W:remaining-paths (HIGH) | unit | `test_golive_custody.test_unsupported_timeout_and_no_watchdog_refuses_admission` |
| GL-CUS-3 | The orphan state table applies to both run and runner containers. A live intent means leave it running. An incomplete or unreadable inventory, or an ambiguous identity, means hold and alert. A complete inventory plus a positively matched orphan means the common labelled stop, with custody kept until death proof. The runner label never creates a cleanup exemption. HM-1 lists runner containers too (today `list_runs` filters `cocolo.kind=run`). | W:consistency; V:consistency; CH-9; S26-ORPHAN | unit | `test_golive_orphans.test_three_outcome_orphan_table`; `test_hm1_lists_runner_kind_containers` |
| GL-CUS-4 | When the runner is lost and the watchdog is unavailable or failed, a recoverable orphan cleanup procedure ends the workload and its spending. Holding custody alone is not enough. | W:remaining-paths (HIGH) | integration + live | `test_golive_orphans.test_lost_runner_without_watchdog_is_cleaned_up_after_recovery`; `probe: lost-runner-cleanup` |
| GL-CUS-5 | Cleanup is complete: containers, anonymous volumes, run networks and the shared proxy, after both stop and HM-1. | BLK-10 | live | `probe: no-volume-network-proxy-left` |
| GL-CUS-6 | Real-ledger recovery covers three cases: a container-route crash; an identity mismatch (on GL-ID-1); settlement without double settlement. The class-only C3/C4 selections pass natively. (The C3 fix 1260e635 is already in base.) | BLK-8; RW:proofs | integration | `test_golive_recovery.test_container_route_crash_settles_once_on_the_real_ledger`; `test_identity_mismatch_recovery_never_settles_against_admitted_account`; `test_replayed_settlement_is_idempotent`; native run of the class-only C3/C4 selections recorded in STATUS |
| GL-CUS-7 | Unreadable custody evidence is preserved: a failed copy never lets a new record replace the original, and copy names never collide. Host reboot retirement stays scoped to host processes and never establishes VM or container death. | CUS-3 (MED, LOW); CUS-5; RV:proofs (e) | unit | `test_golive_custody.test_injected_copy_failure_never_replaces_the_unreadable_record`; `test_two_copies_in_one_second_get_distinct_names`; `test_host_reboot_never_proves_container_death` |
| GL-CUS-8 | The probe finishes the Claude container's login lease after HM-1 proves the orphan gone. | BLK-12 | unit | `test_s26_container_dispatch.test_probe_finishes_lease_after_hm1_orphan_removal` |
| GL-CUS-9 | The host-helper domain keeps its residual protections (see the disposition table): no descendant scan excludes a stale pid entry; leader-pid reuse is recorded; a failed scan of one member never fails the whole scan; a recorded descendant's group and session are checked after it exits; check-then-signal windows re-verify identity. | CUS-1, CUS-2, CUS-4, CUS-5, CUS-E1, CUS-E2 | unit | `test_golive_helper_custody.test_stale_descendant_entry_never_excludes_a_live_session`; `test_reused_leader_pid_is_recorded`; `test_procgroup_failed_led_scan_regression`; `test_live_group_publication_requires_uncertain`; `test_malformed_records_for_identified_leaders`; `test_uninspectable_member_does_not_fail_whole_scan`; `test_exited_descendant_group_and_session_checked` |
| GL-CUS-10 | A crash between a failed custody write and its retry never loses custody. A pid-0 record with no boot identity stays blocking (fail closed), and status shows the owner's `release-custody` step. | CUS-5 | unit | `test_golive_helper_custody.test_crash_between_failed_write_and_retry_keeps_custody`; `test_missing_boot_identity_blocks_and_names_owner_step` |
| GL-TEST-1 | The contained Claude result path is recorded through the real bridge, adapter and recording code with a fake engine. | BLK-11; RW:proofs | integration | `test_golive_results.test_contained_claude_result_is_recorded` (fails when result propagation is removed) |

### Custody residual disposition (source -> requirement)

| Residual | Disposition |
|---|---|
| CUS-1 HIGH (stale descendant excluded from adoption) | Replaced for containers (GL-CUS-1: the process set is custody). Retained for host helpers: GL-CUS-9. |
| CUS-2 (reused leader pid never recorded) | Replaced for containers (GL-CUS-1). Retained for host helpers: GL-CUS-9. |
| CUS-3 MED (failed copy then replaced) and LOW (copy-name collision) | Retained: GL-CUS-7, with an injected copy failure. Records also move out of reach (GL-STORE-1). |
| CUS-4 (test gaps: failed-led-scan regression, publication accepts descendants, malformed-record coverage) | Retained: GL-CUS-9 tests. |
| CUS-5 polling and double fork between polls | Replaced for containers (the cgroup holds every fork). Retained for host helpers: GL-CUS-9. |
| CUS-5 fork-to-journal window | Replaced: intent before create (GL-CUS-1). |
| CUS-5 check-then-signal / check-then-scan pid reuse | Replaced for containers (labelled stop by name and label). Retained for host helpers: GL-CUS-9. |
| CUS-5 child-writable records | Replaced: GL-STORE-1 (A4T-1). |
| CUS-5 crash between failed custody write and retry | Retained: GL-CUS-10. |
| CUS-5 boot_id None keeps a pid-0 record blocking | Retained, fail closed, with an owner step: GL-CUS-10. |
| CUS-E1 led-session adoption window; `_members_of` whole-scan failure | Retained for host helpers: GL-CUS-9. |
| CUS-E2 macOS boot identity (kern.bootsessionuuid; done); descendant group and session after exit | First kept as an existing regression; second retained: GL-CUS-9. |

## G. Live gates (go-live only, Mac AND Linux, disposable state)

GL-LIVE-1 is all the `probe:` steps above on both platforms. Together they cover: the effective VM shares and mounts;
both providers' transports; the nested sandbox; login read refusal; egress isolation; cgroup death; watchdog survival;
HM-1 recovery; independent cleanup of every owned resource; no runner record reachable from inside a real container.
The probe never signs in and never uses persistent owner state. Sources: CH live list; W:ready stage 7; V:ready (c).

GL-LIVE-2 is all the `owner-live:` steps, run by the owner with real sign-ins inside the VM and kept separate from the
probe. They cover: identity binding (GL-ID-1); Codex resume (GL-LAUNCH-3); the L5-L8 lifecycle on both platforms; IP-C
(BLK-14). Each closes its gate in a separate reviewed change.

## Build order (small units, each reviewable alone, red first, behind the closed gates)

Decision prerequisites: **D-U0** (the primary records transport, deadline mechanism, orphan table and the
login-confidentiality mechanism) and **OD-1 to OD-4** (the owner's decisions, recorded in OWNER-DECISIONS) must be
recorded before the units that list them.

| Unit | Content | Requirements | Depends on |
|---|---|---|---|
| U0 | Primary design record for transport, deadline, orphan table and login confidentiality (docs only) | D-U0 | none |
| U1 | Runner gates in ACTIVATION_BLOCKERS; settings-seam pin extended; runner-off kept | GL-ACT-1..3 | U0 |
| U2 | Identity binding (before and after) and denied-claim release | GL-ID-1, GL-ID-5 | U1 |
| U3 | Skipped-marker owner reconciliation step | GL-ID-4 | U1 |
| U4 | Orphan state table, HM-1 lists the runner kind, probe lease | GL-CUS-3, GL-CUS-8 | U1 |
| U5 | Independent deadline gate and lost-runner cleanup procedure | GL-CUS-2, GL-CUS-4 | U4 |
| U6a | Registry resolver, protected store, record inventory, shared lock, anchors | GL-STORE-1 | U1 |
| U6b | Policy provenance and cap bounds | GL-STORE-2 | U6a, OD-1 |
| U6c | Share and mount plan (scratch, logins, egress; never state or store) | GL-CON-1 (plan), GL-CON-10 | U6a, D-U0 |
| U7 | Owner CLI on the registry, warnings, tombstone, named blockers | GL-STORE-3, GL-STORE-10 | U6a |
| U8 | Migration under the fence | GL-STORE-4 | U6a, U7 |
| U9 | runner-write profile, sealed launch, structural native refusal, child marker | GL-LAUNCH-1/2, GL-STORE-6, GL-SCOPE-1 (unit) | U1 |
| U10 | Per-turn transport and session rotation | GL-LAUNCH-3/4 | D-U0, U9 |
| U11 | Composite custody journal, unreadable-evidence fixes, host-helper residuals | GL-CUS-1, GL-CUS-7, GL-CUS-9, GL-CUS-10 | U5, U10 |
| U12 | Writer contention and routing | GL-ID-3 | U10, U11, OD-3 |
| U13 | Child exchange and size bounds | GL-STORE-5, GL-STORE-8 | U7, U9, OD-2 |
| U14 | Immutable imports, helper provenance, host helpers | GL-STORE-11..13 | U13 |
| U15 | Accounting provenance | GL-STORE-7 | U13 |
| U16 | Contained git | GL-STORE-9 | U10 |
| U17a | Login confidentiality and marker protection | GL-CON-11, GL-ID-2 | D-U0, U6c |
| U17b | S20 LOW-B mount isolation (state, scratch siblings) | GL-CON-1 | U6c |
| U17c | S20 LOW-C proxy trust | GL-CON-2 | U1 |
| U17d | S20 LOW-D environment, traversal, ordinary repositories | GL-CON-3 | U1 |
| U17e | Second-channel checks (fds, sockets, MCP, variables) | GL-CON-4 | U9 |
| U17f | Result scrubbing and the Claude result path | GL-CON-5, GL-TEST-1 | U10 |
| U17g | Billing scope | GL-SCOPE-2 | U9, OD-4 |
| U18 | Real-ledger recovery | GL-CUS-6 | U2, U11 |
| U19 | Probe extension (every `probe:` step): probe code only, still no sign-in | GL-CON-6, GL-CON-7b, GL-CUS-5, GL-LIVE-1 (tooling) | U17a-g |
| U20 | Reviews (seccomp, host-helper bodies) and owner image approval | GL-CON-7a, GL-CON-8, GL-STORE-13 (review) | U19 |
| U21 | Live runs: the probe (GL-LIVE-1) and the owner (GL-LIVE-2); then one reviewed change per closed gate; the last enables the combined unit and the runner | GL-LIVE-1/2, GL-CON-9 | all |

## Owner steps

1. Record decisions OD-1 to OD-4 (below) before units U6b, U12, U13 and U17g start.
2. Approve the production image digest built from the reviewed recipe (GL-CON-8).
3. Create or confirm the COCOLO VM, and approve its share layout after U6c (GL-CON-10).
4. Sign in to Codex and Claude inside the VM as CoCoLo logins, and run the `owner-live:` steps: identity binding, Codex
   resume, L5-L8 lifecycle on both platforms, IP-C (GL-LIVE-2). These are separate from the primary probe, which never
   signs in.
5. Make a Linux machine available for the probe and owner runs (GL-LIVE-1/2).
6. During migration: reconcile any ambiguous legacy authority, spend or custody; explicitly resume a preserved STOP; place
   each Mac project inside the shared workspace root (GL-STORE-4, CH-12).
7. Only if a login marker was skipped (GL-ID-4): follow the reconciliation step that status shows.

## Owner decisions needed (product choices only), with recommendations

The primary decides transport, deadline mechanics, the orphan table, login confidentiality, schemas, locks and test
mechanics (V:ready).

- **OD-1 Where the runner policy file lives.** Recommended: in owner state, changed through a CoCoLo command (for example
  `orch policy`). Reason: a policy file inside the project can be edited by a child, which could raise its own budget and
  crash caps at the next run. Owner state is out of every child's reach. The cost is that you change caps with a command
  instead of editing a file in the project. Alternative: keep the file where you keep it today, but CoCoLo refuses it
  whenever it sits inside a folder a child can write.
- **OD-2 Whether the contained orchestrator may ask for writable children.** Recommended: no, read-only only in 0.4.0.
  Reason: the read-only profile is the only one reviewed. Writable children would need the runner-write profile for
  dispatches as well, plus its own review and live proof, which makes go-live larger and later. Move it to 0.5.0.
- **OD-3 What happens when a runner holds a provider's login.** Recommended: confirm the D1060 rule. Other contained work
  moves to the other provider only when its task allows another provider. Otherwise it gets a plain "busy, retry later"
  or a refusal, and is never silently switched to a different provider. Reason: it keeps one writer per login (S20-6) and
  never changes the provider a task asked for. Consequence to accept: while one runner runs on each provider, no other
  contained work can start until one ends. Several logins per provider would fix this in 0.5.0.
- **OD-4 Billing checks during runner sessions.** Recommended: billing is unavailable while any runner session runs, and
  resumes when the session ends. Reason: containing billing is S27b work. Pulling it into this unit makes go-live bigger
  for a short pause in billing checks. Choose to contain it now only if S27b is a product priority anyway.

## Moves to FEATURES-0.5.0 (not in this go-live)

- Several CoCoLo logins per provider, so concurrent runners or dispatches no longer contend for one writer (OD-3). S26
  MED-1 forbade adding them now.
- Independently measured spending enforcement, from provider-side measurement instead of child-reported usage
  (GL-STORE-7).
- Writable dispatch requests from the contained orchestrator, if OD-2 is decided as recommended.
- Automatic recovery from child-planted coordination markers. 0.4.0 names the blocker and keeps owner stop working
  (GL-STORE-10).
- Configurable concurrency limits for contained work (already 0.5.0, TERM-19).
- Containing C5 billing during runner sessions (S27b), if OD-4 is decided as recommended.
