# H-N09: proposed share layout for CoCoLo's machine (for the owner)

Status: PROPOSAL. Nothing here creates a machine, a folder or a setting, and containers stay off
(`container_launch.ACTIVATION_BLOCKERS` is unchanged, `vm_share_layout` still holds).

## The layout

One Mac folder is shared into CoCoLo's machine, and only that folder. It is the machine setting's
`workspace_root` (docs/configuration.md "S19b"), strictly inside its `workspace_base`, never your home or
anything above it. Inside it, CoCoLo uses four owner-only (0700) folders:

| Folder | What it holds | Who sees it |
| --- | --- | --- |
| `<root>/workspaces/` | the workspaces a child works in | a child gets ONE workspace, read-only (runner-write: that one writable) |
| `<root>/bridge-inputs/<run token>/` | one run's credential-free bridge input | that run's child only, read-only |
| `<root>/egress/<project id>/` | the egress proxy's connection records (`egress.log`) | the project's egress proxy only, never a child |
| `<root>/login-staging/` | optional trusted login staging (only if the GL-CON-11 mechanism needs it) | no container at all |

Never shared, never inside, equal to or above the shared root (checked by real path AND by identity on disk,
so links, case aliases and macOS firmlinks count):

- the CoCoLo state root: the runner store, its launch journal, the network authority folder
  (`<state>/projects/<id>/egress/`, which keeps the network policy lock), logins, writer markers, the proxy's
  ownership record (`<state>/egress-proxies/`) and every other secret;
- the host's private scratch: the bridge's `control.parent` (raw answers, claims, other runs) in
  `codex-agents-scratch`, and the owner tools' `agent-orchestration-owner`;
- your home folder and anything above it.

On Linux there is no machine: the same subfolders live in the workspace base (the configured
`workspace_base`, else `$XDG_RUNTIME_DIR`), and the same protected folders are refused.

## What the code now does (unit-proven, gates still closed)

- The production egress manager writes the proxy's records to `<shared root>/egress/<project id>/`
  (`container_launch.egress_paths` / `networks_for_runtime`); the policy lock stays in the protected
  authority folder under the state root (`network_policy`, `RunNetworks.authority_dir`). The proxy ownership
  record and the launch journal stay in the state root.
- The production VM guest adapter (`container_runtime.guest_layout_refusal`) runs before every container
  create on a machine (`ContainerRuntime._machine_refusal`) and in the HM-5 health check (`health_vm`): an
  incomplete guest inspection, any share but the one root (by podman's tag), any nested mount or second
  mount of the share in the guest, or a root that reaches a protected folder is refused.
- `container_runtime.engine_mount_refusal` checks an engine (or planned) mount table against the layout.
- The runner-write mount plan (`container_launch.runner_write_mount_plan` / `validate_runner_write_plan`) is
  built from the read-only plan of the same launch, differs from it only in `/workspace` being writable, and
  is validated before every write launch; the read-only plan and its dispatch guards are unchanged.

## How the owner creates CoCoLo's machine while containers are off

Setup's machine step (`scripts/setup_wizard/flow.py` `vm_step`) runs only when containers are on and never in
an update, so today it does not run. The proposal, for the owner to decide (nothing is done for you):

1. Pick the shared root, for example `~/CoCoLo/share` with base `~/CoCoLo` (not your home, not above it, not
   holding the CoCoLo state folder or `~/Library/Caches/.../codex-agents-scratch`).
2. Create the machine with exactly that one volume, the command `container_runtime.machine_init_args` builds:
   `podman machine init --cpus 2 --memory 4096 --disk-size 30 --volume <root>:<root> --update-connection=false cocolo`.
   The README's `podman-machine-default` is NOT used: CoCoLo refuses any machine not named `cocolo` or
   `cocolo-<suffix>` (`machine_spec_refusal`), and its default volumes (/Users, /private, /var/folders) would
   share far more than the root.
3. Add the `machine` key to `user-settings.json` by hand (docs/configuration.md allows editing it):
   `{"machine": {"name": "cocolo", "memory_mib": 4096, "cpus": 2, "disk_gib": 30, "workspace_root": "<root>",
   "workspace_base": "<base>"}}`. With containers off nothing reads it for a launch.

## Live probes still needed (the primary's later work, both platforms)

Each on the Mac (CoCoLo's machine, libkrun) AND on Linux (Lima `cocolo-linux`, no host shares), with disposable
state; no probe signs in or uses persistent owner state:

1. `probe: vm-shares` (GL-CON-10, RQ:85, H-LIVE-12): the guest's mount table shows exactly the one root share
   (Mac) / no host share (Linux); the guest adapter accepts it and refuses an added share, a nested mount and a
   root reaching the state folder.
2. `probe: state-scratch-store-reads-refused` (GL-CON-1, RQ:74, H-LIVE-04): from inside a child, reads of the
   state root, a `control.parent` sibling and the runner store fail; only its workspace and input leaf exist.
3. `probe: runner-records-unreachable` (GL-STORE-1, RQ:91, H-LIVE-13): from a runner-write child, the store, the
   launch journal, the network authority folder and the proxy record are unreachable, and the egress records
   folder is mounted only in the proxy.
