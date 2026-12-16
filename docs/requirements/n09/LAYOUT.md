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

## Proposed versus enforced (fix round 1, A5)

PROPOSED (owner decision, not yet true on any machine): the folder names above, that workspaces and bridge
inputs are created inside `<root>/workspaces/` and `<root>/bridge-inputs/`, and the machine itself. Today
nothing creates these folders except the egress records folder (below), and the bridge still prepares its run
workspaces in its private scratch (`bridge.private_workspace`), which the checks below now REFUSE as a child
mount: moving workspaces into the shared root is integration work before activation (STATUS.md H-N09-4).

ENFORCED in code (unit-proven only; containers stay off, no live proof yet; paths are under
`packages/codex-agents/native-package/.codex/orchestration/codex_agents/`):

- Effective mounts, every launch (read-only AND runner-write): after `podman create` and BEFORE `podman start`,
  `ContainerRuntime._launch_reviewed` (container_runtime.py:2135) calls `_effective_mount_refusal`
  (container_runtime.py:2366), which reads the created container's `Mounts` with podman inspect and refuses and
  removes the container unless they equal the approved plan exactly (`_planned_mounts`, container_runtime.py:2340,
  the same rows the create arguments use), only `/workspace` is writable and only for runner-write, nothing reaches
  the protected folders, the egress records or login staging (`_child_mount_guard`, container_runtime.py:2350),
  and no mount is the shared root or a folder above it (`_is_or_above`, container_runtime.py:1699). The existing
  after-start read-back (`_start_checks`, container_runtime.py:2431) still compares the mounts again.
- `engine_mount_refusal` (container_runtime.py:1632) refuses an empty or unreadable table, and any row outside the
  exact intended launch (given `intended`) or, without it, any bind that is not the run's own workspace or its one
  bridge input leaf.
- Protected folders (`protected_roots`, container_runtime.py:1594): the state root and the host's private scratch
  containers. When the scratch base cannot be found it raises (fail closed); every caller then refuses: the guest
  adapter (`_machine_refusal`, container_runtime.py:1802; `health_vm.py:192`), the launch read-back, the runner-write
  plan and `egress_paths`.
- The production VM guest adapter (`guest_layout_refusal`, container_runtime.py:1610) runs before every create on
  a machine and in HM-5, as before.
- Egress: the proxy's records folder is `<shared root>/egress/<project id>/` (`egress_paths`, container_launch.py:419);
  `networks_for_runtime` (container_launch.py:440) refuses an existing authority, `egress` or records folder that is
  a link, not this user's or not mode 0700 (`_require_private_folder`, container_launch.py:432). The proxy mounts
  only that folder (run_network.py:443, read back exactly at run_network.py:690). Every authority record stays in
  the state root (STATUS.md "Records RunNetworks writes").
- The runner-write plan (`validate_runner_write_plan`, container_launch.py:144) now also requires the exact plan rows
  (container_launch.py:169), before any network or container exists.

## Linux (no machine, layout None for the guest adapter)

There is no VM guest to inspect, so `guest_layout_refusal` is not used. Linux is protected by the same per-launch
read-back: `_child_mount_guard` takes the workspace base as the root (exactly where `egress_paths` puts the egress
records), so on Linux every launch also refuses a mount that reaches the state root, `$XDG_RUNTIME_DIR`'s private
scratch containers, `<base>/egress`, `<base>/login-staging`, or the base or anything above it. Without
`$XDG_RUNTIME_DIR` every launch is refused (fail closed). Containers on Linux run with no host share beyond these
binds (no machine); the live probes below still have to show it.

## Login staging

Nothing in CoCoLo creates, writes or mounts `<root>/login-staging/` today; it is only a reserved name, kept so that
H-U21C-2 can use it if the trusted login mechanism needs it. It holds no credentials at rest (it does not exist), and
it is kept out of child reach in code: every launch refuses a mount that is, holds or lies inside it
(`_child_mount_guard`), and on a machine `engine_mount_refusal` accepts binds only inside the workspace and bridge
input roles. If H-U21C-2 needs it, that unit must show that it holds no credential at rest and is mounted into no
container; otherwise it is dropped from the layout.

## Secrets outside the CoCoLo state that stay unshared

- Your home folder and everything above it are never the shared root (`machine_workspace_root`); on a Mac only the
  one root is shared, so `~/.ssh`, `~/.codex`, `~/.claude`, `~/.config` and every other provider or tool
  configuration in your home are not visible in the guest unless the root is placed over them, which the home
  check refuses for the home itself. The proposal puts the root in its own folder (for example `~/CoCoLo/share`),
  never above or holding those folders.
- Inside a child: no login mount is ever planned (GL-CON-11, `_planned_mounts`), the environment is the reviewed one
  (`login_store.child_environment`, read back by `effective_start_problems`), and HOME is a private tmpfs.
- Not enforced by name today: a shared root placed inside your home next to (not over) `~/.ssh` is accepted; the
  checks rely on the root holding only CoCoLo's folders. A named exclusion list for home secrets is not built
  (STATUS.md, open).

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
