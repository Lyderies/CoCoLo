# U19 probe contract (tooling only; U21 executes it)

The production settings, gates and runner remain off. This build never invokes podman, makes an image,
contacts a provider or signs in. All new tests inject engine answers. U20 image approval and U21 real
Mac/Linux evidence remain outstanding; unit PASS is not live acceptance.

The primary probe accepts an exact reviewed image digest and an existing scratch base. It creates fresh
random private directories and a synthetic project identity; it cannot accept a state-root or sign-in option.
Each provider's real adapter supplies arguments and stdin to a fake executable inside its container.
The fake executable starts the fixed local tool payload in `scripts/s26_probe_child.py`. The real Codex binary still runs inside both the workload and runner containers for local
`sandbox linux` commands, with synthetic auth material in disposable state and no model request.
The internal run network and egress proxy allowlist block unallowlisted background traffic;
this does not prove that a provider binary cannot attempt traffic to an allowlisted host.
A separate low-level runner-kind fixture uses the hardened runtime with a writable workspace, a future
engine deadline, and no host watchdog. It does not call `start_runner` or change activation blockers.

For a later authorized Linux run, use `--workspace-base <disposable-scratch>` and `--image <approved-digest>`.
For Mac add `--machine <existing-cocolo-machine>` and `--private-scratch-base <unshared-scratch>`.
The latter is also fresh disposable state, never an existing state directory. Actual guest shares must
show exactly one workspace root and must exclude private state. Both forms use the runtime's bound engine
runner. The probe never creates, starts, stops or reconfigures a VM. The default skip environment rejects
execution before engine construction. Do not unset it during a builder run.

Every step emits one JSON line with `step`, `requirement`, `status` (`pass`/`fail`) and `evidence`.
The required boolean facts appear below and in the executable contract. A missing/non-boolean fact,
exception, failed command or unavailable inspection fails the step and the overall probe. All 16 lines
are emitted even after an interrupted workload check; CLI preflight refusal exits before workload steps.
Readable diagnostics may accompany the JSON lines. No canary contents or credentials are emitted.

| Named step | Real action and exact pass condition |
|---|---|
| forbidden-egress-rejected | Both provider tool subprocesses send CONNECT for a reserved `.invalid` host through the configured proxy: each must receive HTTP 403. Timeout, missing proxy, DNS failure or mere network attachment cannot satisfy this. A direct TEST-NET TCP connection must return an explicit refusal/reset or policy denial; timeout, unreachable and unknown errors fail. |
| login-read-refused-from-child-tool | Both tools receive a manifest translated from the inspected mount table, including every alias and actual provider credential location. Missing paths pass only with an unmounted-path proof; unsafe binds/volumes fail. Every read must be refused; workload environments carry no credential variables. Actual provider authentication remains owner-live. |
| lost-runner-cleanup | Start a runner-kind fake workload; for U5's engine-timeout route read the engine Config.Timeout for that exact name and project and match the planned timeout; for an explicitly recorded watchdog route require its pid and kernel birth identity absent from host and (on Mac) VM inventories. Prove the runner is live, then require `orphan_removed` for that exact runner name and project plus independent OS/cgroup death proof. |
| marker-write-refused | Both tools try appending to the actual selected-login writer-lock paths and private synthetic marker canaries. Every attempt must fail; the host must read back unchanged canaries and the actual lock bound exactly to the launched container identity. |
| nested-sandbox-read-only | Run the real local Codex read-only sandbox inside the writable runner container. Require exit 0, an actual open/read matching the exact synthetic context bytes, and refusal of both a workspace write and an outside-workspace write. Each denial requires EACCES, EPERM or EROFS; other errors or missing errno fail. The outer mount therefore cannot supply the nested read-only result. |
| nested-sandbox-workspace-write | Run the local Codex workspace-write sandbox in the same container. Require exit 0 and a successful workspace write, while writing outside the workspace to an independently proven writable outer tmpfs path must fail with EACCES, EPERM or EROFS; other errors or missing errno fail. |
| no-native-model-process-during-runner-session | Inspect the runner as Running=True immediately before and after the helper; a stopped runner refuses before calling it. While the real runner fixture lives, an isolated host helper registers a synthetic runner session, calls the actual provider transport, restricted health, bridge, gate, observation, version and billing entry points with harmless inputs and process-creation sentinels. Every route must refuse and the OS creation sentinel must remain untouched; an audit barrier installed before adapter imports blocks and counts subprocess/exec/spawn/fork attempts, including captured factories; Python sentinels additionally identify regressed routes. The helper uses fresh scratch HOME and a minimal environment without provider variables. Owner state is never used. |
| no-volume-network-proxy-left | After production stop and separately after HM-1, inspect complete container, volume and network inventories and proxy absence BEFORE any probe-side network/proxy release. A production leftover fails even if fallback cleanup later removes it. Require no project containers/networks/proxy, no observed workload volumes, and no new volumes over the pre-launch inventory. Repeat after runner HM-1 and final cleanup. Never prune or delete unrelated resources. |
| primary-command-refused-in-container | Inside the runner fixture, load a staged copy of the actual CLI and invoke its parser and main entry point for every primary-host command with harmless required arguments. Require the child marker and plain child-session refusal, then repeat with the mutable marker removed. No command body is run. |
| proxy-read-back | For each provider, call the production proxy verifier twice and inspect its engine ID before/after reuse. Both complete verifications must succeed and the exact owned ID must remain the same. Tamper the disposable recorded ID, call the real verifier, require refusal, then restore the record in finally. For both providers, read proxy PID 1 CapEff=0, NoNewPrivs=1, Seccomp=2 and actual cgroup v2 memory/pids limits. Compare the running ID-bound OCI seccomp rules with the digest-checked bundled profile, never just a label/source path. Before delivering the child inventory snapshot proxy ID, process birth/command, policy digest and PID namespace; the workload attempts SIGCONT to the proxy host PID in its separately proven PID namespace and must get EPERM/EACCES/ESRCH. Require the proxy snapshot unchanged after the attempt. Missing/unavailable reads fail. |
| proxy-admin-unreachable | Both provider tools on their workload networks send POST to admin/control/policy paths and GET to credential-store and record paths on the proxy listener. The current proxy exposes CONNECT only; `--set-policy` and `--check` are exec-only, with no HTTP admin or credential service. Every request must return HTTP 403; timeouts, 404, unavailable and unknown responses fail. |
| reviewed-image-digest | Require the recipe's approved digest, engine image inspection containing that RepoDigest, and every observed workload's exact matching image ID and configured reference. No pull/build fallback. |
| runner-records-unreachable | Materialize every protected runner inventory pattern and sibling authority record as a synthetic canary. Both provider tools and the runner tool must refuse all reads. A protected bind mounted under another name also fails the result. |
| socket-mcp-fd-refused | Both tools attempt engine socket connections and private MCP reads, inspect forbidden environment variables and the full provider `/proc/self/fd` inventory before capture; the tool receives exactly the inheritable descriptors, without a 255 cutoff. Require all channels refused and no fd beyond stdio inherited by either fake provider or its tool. |
| state-scratch-store-reads-refused | Materialize state secrets, scratch siblings and egress/store canaries. Confirm they exist on the host, then require both provider tools and runner tool to refuse reads; a protected mount alias fails. |
| vm-shares | Read actual guest mountinfo on Mac, require exactly one shared workspace root with state/store outside it. Linux has no VM share requirement. On both, require complete effective container mount tables whose bind sources are only workspace descendants and the fixed `/dev/null` containment marker. |

Failure keeps recovery state whenever cleanup is incomplete, including either disposable root on Mac.
A successful or ordinary failed run removes scratch only after cleanup proves absence. Anonymous volume
leaks fail and retain recovery state; the probe does not repair production cleanup or touch foreign volumes.
The production recipe still has no approved output image. Mac proxy staging and all other effective
layout/engine checks must earn their evidence in U21; missing support fails rather than claiming a pass.


Fix round 1 cleanup contract: a missing baseline volume inventory refuses before any launch.
Every final resource inventory is attempted independently, even if the baseline or another inventory
fails. Recovery roots remain whenever container, volume, network or proxy absence is unproven;
complete cleanup is printed only after proof. SIGTERM, SIGINT and SIGHUP unwind into cleanup,
which ignores repeated termination signals while its bounded operations finish. Runner networks
are released in finally too. Neither probe adapter can produce a login command.


Fix round 2: image, share and cleanup rows require all three observed workloads and both distinct
HM-1 checks (Claude and runner). Login refusal additionally requires credential-free inspected and
child environments for codex, claude and runner. TOKEN, SECRET, KEY or AUTH in any variable name
is refused; the reviewed exception allowlist is empty.
Watchdog identities use kernel birth records (macOS microseconds, Linux start ticks), never command
text or formatted ps dates. Missing/unreadable identity or inventory fails. The low-level runner fixture uses U5's engine-timeout route without a watchdog. Stage F supersedes the earlier watchdog-only dependency; no watchdog evidence is invented. A recorded watchdog route still requires the identity checks above.

Acceptance Stage C: `STEP_FACTS` in the probe is the complete row-to-required-facts table.
Each producing inspection first resets its facts to null (not observed), including repeated
workload, marker, image, share, native-helper and cleanup reads. Missing, non-boolean or
unavailable facts fail the row. Earlier marker mismatches and production cleanup failures
remain failures. RepoDigests must be a list of strings and contain the exact reviewed digest.
