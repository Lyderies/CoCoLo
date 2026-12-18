# F5: contained Claude init admission (BLK-15 / S47D-K1)

Authority: GO-LIVE-BLOCKERS.md.txt row 15, line 25, and PLAN-S26-GATES.md.txt lines 23–24 in reviews/040-g4-briefs-b of the control repository; review 040-g4-briefs-b-run-20261218-130303. Prerequisite F4 and F4d (D1894) is present. Runner and containers remain OFF.

G4F5-1: Before delivering any fixed-command contained Claude frame to a consumer, apply bridge._check_claude_init with the host-selected model and tools. The memory fence, permission mode, plugin allow-list, tools and MCP checks must agree exactly with the bridge. Missing init (including EOF), malformed JSON/non-object init, and every rejected init stop the owned container with the existing refusal code. No result, worktree write acceptance or child ledger entry may escape a refused stream. A valid init must permit subsequent output. Existing bridge checks, stream bounds, scrubber and custody proof remain intact.

Use fake engines, fake frames and disposable state exclusively. Requirement → failing tests → implementation → green evidence; no commits in the Codex sandbox. New tests belong only in test_g4_f5_contained_init.py. Native and owner-live proof remain distinct from fake unit proof.

## Incoming obligations

BLK-15 / S47D-K1: close the fixed-command init-check gap for G4 sub-gate 4.8. F4 / F4d (D1894): consume their existing scrubber without modifying it. The continued scope receives the three H-G4F5 IDs below under D1902.

D1902 scope extension (continued unit, not a fix round): H-G4F5-CODES requires all twelve init/missing/malformed stop codes listed in STATUS to survive durable journal validation, status wording and recovery unchanged. H-G4F5-MONITOR requires the real `runner.dispatch_child_exchange` → `ContainerLauncher.start_dispatch` route to install host init monitoring before returning anything trusted; fake production-entry tests cover each applicable rejection and a valid control without preparing an execution ticket. Monitoring and stop callbacks must run outside journal and network-policy locks (E2 lock order). H-G4F5-TESTFIX authorizes only valid-init setup and protocol-frame filtering in `BridgeRefusalTests`; every existing assertion remains unchanged. These obligations extend G4F5-1 without weakening it. H-G4F5-LIVE and H-G4F5-NATIVE remain primary acceptance obligations.

The prompt-only init handshake must return the running handle once init is admitted, even while its output pipe remains open, so the runner can continue handling control requests. Only the local log follower ends on successful admission; the valid container continues. Refusals still stop the container before returning. This route publishes no child frames or results.

## Acceptance

F5c native-run correction: the S47D-R3 statement in child_launch.py and docs/security-model.md must name the bridge run, billing probe, runner session, in-image container command and S26. Describe the prompt-only direct dispatch's host init checks (memory, permission mode, plugins, tools, MCP, missing/malformed init), stopping the container on failure, and containers remaining OFF until S26 go-live. Preserve the S47D-K1 exclusions of broader claims and the existing memory-fence wording tests. No test assertion changes are authorized or needed for this correction.

Seven individually failing fake-engine regressions (memory, permission, plugin, tools, MCP, missing init, malformed init), a valid-init control and verdict parity. Run the named affected modules and metadata checks. H-G4F5-LIVE remains with G3 / G4 sub-gate 4.8.

## Scope disposition

D1902 authorizes launch_journal.py, container_launch.py, runner.py and fixture-only changes in test_golive_results_accc.py. The three original scope blockers are implemented and covered by fake unit proof. Native affected-suite acceptance, independent review and H-G4F5-LIVE remain outstanding; nothing is activated.

## Fix round 1 (review 040-g4-f5-review-run-20261218-160418)

G4F5-1 remains the requirement for all seven corrections. Successful init admission requires confirmed local follower and watchdog cleanup; a failed watchdog reap refuses with watchdog_unavailable (durable monitor_unavailable). Runner monitoring must be asynchronous and cancellable on exchange close or dispatch gates, with silent open pipes stopped by the absolute deadline. No handle is trusted before successful admission. Unexpected monitoring exceptions expose only monitor_unavailable and fixed host wording. Prompt-only commands use --permission-mode dontAsk and --verbose, matching bridge policy. UI overflow/malformed tests include subsequent valid init and result, and direct dispatch enforces the same cap. Concurrent cleanup retains the first recorded stop reason. Canonical spawn inventory ordering is declared in assertions.md. Original red commit: d5300753f.

## Fix round 2 (confirmation 040-g4-f5-confirm-run-20261218-165925)

G4F5-1 / H-G4F5-MONITOR: closing the production dispatch gate (owner pause, STOP, or any dispatch_block reason) cancels pending init and independently queues an owned container stop. Exchange close must arrange and track that stop even after successful monitor completion, without another poll. Cleanup callbacks remain outside journal/network-policy locks; cancellation returns no trusted handle. Stop is attempted and tracked through normal custody, with unconfirmed death retained for reconciliation; death is not guaranteed. Regressions reach drain_inbox with the real dispatch gate and use events/fake clocks, never elapsed-time acceptance thresholds. Preserve all existing refusal and trust assertions.
