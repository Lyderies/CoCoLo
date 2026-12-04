# Launch coverage

`child_launch(provider, argv, environ, purpose=..., path=...)` returns the final
argv and environment. Task arguments and process custody remain with the existing
adapter. The path selects its existing byte-for-byte contract: bridge restrictions
retain their original position and checked environments are copied unchanged.
The runner (both providers) and the fixed in-image container commands (both
providers) lacked the S-1 restrictions and receive them; the Codex runner retains
its initial or resume command prefix, and both runners retain their original
provider-specific environment scrub.
The existing Codex gate restriction assertion is retained. Reapplying a profile
is idempotent. Fixed diagnostics and owner login use explicit non-model purposes;
wrapper diagnostics validate their configured executable prefix plus fixed suffix.

Fix round 2 replaced the universal flag contract with an order-independent S-1
property per path (see [assertions.md](assertions.md)); all subcases are green.

| Entry path | Shared-profile boundary | Unit evidence |
| --- | --- | --- |
| Codex/Claude bridge, worker execution, verifier and client-check model turns | `CodexAdapter.bridge_launch` / `ClaudeAdapter.bridge_launch`; environment sealed again in `bridge_run_*` | both bridge argv cases; existing prompt stdin tests |
| Codex runner initial and resume | `CodexTransport.argv_for` and environment in `start` | captured `ProcGroup` argv for both turns |
| Claude runner | `ClaudeTransport.argv_for` and complete launch in `start` | runner argv case, structural process-argument check, existing runner tests |
| Claude billing worker preparation | `billing_probe_arguments` and `_prepare` | billing-worker argv case |
| Direct Claude billing probe and its execution | `bridge_claude_billing_probe`, `bridge__run_claude_billing_probe` | billing-direct argv case |
| Codex preparation/client support check | `providers_codex_exec_options` | exec-help/preparation argv case |
| Both provider version/preparation checks | `providers.read_client_version` | both version/preparation cases |
| Both adapter health checks | `ReadOnlyAdapter.health` | both captured diagnostic argv cases |
| Runner Codex readiness version check | `Runner.codex_unavailable_reason` | structural builder/process-argument check; same fixed version diagnostic |
| Claude account observation | `providers_observe_claude` | captured auth-observation argv; unchanged provider environment assertion |
| Codex account observation | `ReadOnlyAppServerSession.__init__` | captured observation process argv |
| Codex gated transport | `codex_gate.open_session` | captured gate process argv; exact existing argv assertion strengthened |
| Claude gated transport | `gated_command` and `GatedLaunch.spawn` | gate argv case; existing gate tests |
| Both provider container model commands and owner login | adapter `container_command` / `container_login_command`, then `LoginStore.start` seals full plan | four container/login argv cases; existing S20 login tests |

`codex_preparation` itself never starts a provider process: it resolves/prepares
the client and delegates support/version checks to the listed provider helpers;
execution is through the worker/bridge. There is no Codex billing-model probe.

The two Phase B shaped contract names are `NO-EXTRA-NETWORK` (“no network beyond
the provider endpoint”) and `NO-AGENT-TOOLS` (“no agent-launching tools”). The unit
cases contain `provider`, `name`, `entry_point`, `script`, `expected`, and `pending`.
They inspect 20 built argv vectors, for 40 contracts, with an explicit pending
real-CLI-recording statement. Model cases check the launch restrictions; fixed
diagnostic/login cases check they cannot execute a model turn. These are not
network observations or a proof that arbitrary shell commands cannot make agents.

## Structural inventory

`s1_launch_structure.inventory` scans every package Python source file for adapter
builders and process-launch calls, including static embedded Python programs,
subprocess imports/assigned aliases,
process-group wrappers, custody factories, and OS spawn/exec calls. The complete
enumeration is pinned in `tests/fixtures/s1-launch-inventory.json` (relative to the
Codex package). An added sink, duplicate sink, or provider builder changes the
inventory and fails; every known provider builder must call the shared profile.
Known provider process sinks must consume the profiled argv, with the Codex
runner's checked `argv_for` as its explicit delegated boundary.

Negative controls add Codex/Claude launch paths, imported and assigned Popen
aliases and embedded Python, remove the real runner profile call, and pass raw argv despite an unused
profile call. Each is detected. A baseline inventory update alone cannot excuse
a provider builder missing its profile call.

Generic process boundaries (`bridge.run_child`, `runner_proc`, process-tree and
execution-custody factories) receive argv already built above. Other pinned sinks
run the watchdog, project/collector services, signature verification, process
listing, git, or operational commands; they do not construct provider model
children. Container runtime's embedded guard starts the previously supplied
container command. Both the outer runtime sink and the embedded guard's own
subprocess sink are enumerated as generic boundaries; neither builds provider argv.

S53g (0.8.86 batch) added two reviewed entries. The orchestration guard's `default_ancestry` runs `/bin/ps` to read its
own parent chain (a process listing, never a provider child); it is pinned as a sink. The guard's shell analyser
`enforce_guard.py:_Analysis.command` holds the words `codex`, `exec` and `-p` because it decides whether a command would
start an agent; it builds no argv and starts nothing. It is listed in `DETECTORS` (tests/s1_launch_structure.py) with
that reason and pinned under `detectors` in the inventory, never as an implicit exemption: a listed detector that gains
any process sink is reported as an unprofiled builder again (`test_listed_detectors_are_exempt_only_while_they_cannot_launch`).
