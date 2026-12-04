# S-1 child launch boundary (decision 1020)

Code-writing builder exception; branch `fix/0885-result-fields`. No commit,
install, version bump, provider call, or real-CLI recording is authorized here.
Acceptance: no HIGH; defects in these requirements fixed before handoff.

| ID | Observable requirement | Red test written before implementation |
| --- | --- | --- |
| S1-1 | One `child_launch` function supplies the argv, configuration overrides and environment for every Codex/Claude child: bridge (including workers/client checks), runner initial/resume, billing probes, preparation diagnostics, observation, gated transport, and container execution/login. Codex model children receive the bridge's plugin and collaboration denial. | `ChildLaunchTests.test_single_profile_and_environment` (missing function); `StructureTests.test_package_launch_inventory` (independent builders) |
| S1-2 | Package-wide structural enumeration of provider argv builders and process sinks rejects an unreviewed launch or a builder bypassing the shared profile. Negative controls inject new builders and process launches and remove a profile call. | `StructureTests.test_package_launch_inventory`; `test_new_launch_and_bypass_controls` |
| S1-3 | A runner-launched Codex child's actual process-bound argv disables plugins, both multi-agent features, and native collaboration tools, on initial and resumed turns. | `ChildLaunchTests.test_runner_process_argv` (missing disable flags) |
| S1-4 | Phase B shaped plain unit cases check “no network beyond the provider endpoint” and “no agent-launching tools” over every built launch argv. Diagnostics/login cannot request a model turn. These are configuration contracts; real network/tool recordings remain a later gate. | `ChildLaunchTests.test_phase_b_contracts_every_path` (runner/container/probe gaps) |
| S1-5 | Investigate only: document installed Codex 0.169 support and limits for a CoCoLo-owned CODEX_HOME/config with deny-by-default features; cite installed help/config documentation. No implementation of that design. | `ChildLaunchTests.test_deny_by_default_note` (missing design note) |

Existing assertions may be strengthened for intentional argv additions, never
weakened; every proposed adjustment is recorded in `assertions.md`. Test execution
uses only `~/Code/temp/orchestrator-child-liveness/tools/run-tests.sh` with named
modules. Catalogue generation must be byte-identical twice; ruff must pass.
