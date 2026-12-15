# 108g callers and wait paths (fix round 1)

Time model: the 60 s `START_TIMEOUT_SECONDS` counts from the host spawn. Before it, `_service_entry` (runtime digest
verify, pin, launch-target check) runs outside the wait: 1.2 s idle, 5.2-5.8 s at 3x CPU load. Worst refusal for a live
host that never publishes: about 60 s + verify (about 66 s at 3x load) instead of about 8 s + verify.

## Product callers of ensure_project_host (only via `_start_project_host`, cli.py:986)
`_start_project_host` itself starts with a registry/collector step; none of its callers sets a timeout of its own.

| Caller (cli.py) | Command | Outer budget | Fires before the 60 s wait? |
|---|---|---|---|
| 1029 `_moved_learning_command` | owner learning commands of a moved project | none (the CLI process) | no |
| 2110 `_start_routing_project` | routing reads | none | no |
| 3404 | `learning-start-project-service` | none in the CLI; the setup wizard runs it in-process (`scripts/setup_wizard/flow.py:1695`, `run_owner_cli`) in the "handover" scope, end-to-end deadline 600 s (`inproc.py:39`) | no (600 s > 66 s) |
| 3661, 3694 | `learning-open-host-run` | none | no |
| 3744, 3785 | route opening inside `learning-open-host-run` | none | no |
| 3905 | `learning-open-orchestration` and the other orchestration commands | none | no |
| 3951 | `learning-orchestration-report` | none | no |

No other product code calls `ensure_project_host`: the Go terminal (`packages/terminal/src`) does not run these commands
(its only engine calls are `session.open` and `session.close`), `setup.sh` reaches the start only through the wizard above,
and the runner/client code (`runner.py`, `client_runtime.py`) only reads the hint and reports `project_service_unavailable`
/ `orchestration_client_unavailable` after the start returned. The model's own tool timeout around a CLI command (outside
this repository) is the one budget not under our control; it is unchanged in kind. No product change needed.

## Test harness callers (not edited; no assertion changed)
A start now only takes longer than before when a host is alive and never publishes (a failure case), or the machine is
slow; an exited host is refused at once as before. Their budgets: `test_project_service_startup.cli` 30 s (line 82),
`test_account_host` 40 s, `test_project_cold_start_r4` 40 s, `scripts/e2e_checks_*` `step`/`DISPATCH_TIMEOUT` 120 s and
others. In a hung-alive-host failure case these now time out (TimeoutExpired) before the 60 s refusal instead of
showing the refusal message; no test exercises that case (the refusal tests use an unregistered project or a stopped
service, where the host exits at once). Modules that assert the refusal codes were rerun (see the fix-round report).

## Wait paths in `_spawn_and_wait` (project_host_client.py)
- Host alive: polls `serving()` every 20 ms to the deadline. Before 8 s from the spawn, after 60 s.
- Host exited, not serving, no live lock holder, no collision reason: refused at once (unchanged).
- CI2 (host exited because another live host holds the host lock and has not served): waits until it serves or its lock is
  released, within the same deadline counted from the spawn. Before: at most 8 s; after: at most 60 s. YES: a hung other
  host that holds the lock but never serves is now waited for up to 60 s. This matches the intent (a live, not failed host
  is waited for) and the cost is the same accepted cost as for the own host. Tests:
  `HostStartWaitTests.test_HS_WAIT_2_CI2_*` (publishes at 30 s: served; never: refused at 60 s).
- R4 (collision reason with no live lock holder): 3 s grace, `min(3 s, time left)`: unchanged, about 3 s
  (`test_HS_WAIT_2_R4_*`).
- A host that reports a failure but does not exit: not detected early. The report file is read only after the process has
  exited, and the host exits right after printing its report (`project_host.py` ends with `os._exit`), so this case does not
  arise from the product host; it would be waited for to the deadline.
- Locks during the wait: none held across it. Each 20 ms poll takes `hint.lock` shared, non-blocking, for at most
  `HINT_READ_WAIT_SECONDS` (1 s; a start's own host holds it only for its start), reads the hint and probes the host
  lock shared non-blocking, and releases both at once.

## HS-WAIT-3 evidence (integrity, locks, publication validation unchanged)
The only product change is the constant value (diff of `project_host_client.py`; the runtime digest and the module's AST
hash pins moved with it). HS-WAIT-3 is linked in the catalogue to the two `test_dupd1_service_launch` tests below (tagged `HS-WAIT-3`). Existing tests that exercise those paths and passed: `test_dupd1_service_launch`
(`test_a_clone_start_whose_installed_runtime_differs_starts_nothing`, `test_copy_is_pinned_before_verification_and_until_start_returns`,
`test_editing_helper_and_its_local_digest_is_refused`), `test_u20_helper_corrections`
(`test_valid_protected_host_tamper_refuses_real_spawn_boundary`), `test_project_service_startup` (`test_CI2_*`, hint and host lock).
