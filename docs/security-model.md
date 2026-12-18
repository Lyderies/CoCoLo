# Security model

This page explains what COCOLO release 0.3.4 (Codex package 0.8.32) protects, how, and
what it does not protect against. It is the exact version of the README's "Safety, in short". It is for users deciding whether to run it and for
contributors changing it. To report a vulnerability, follow [SECURITY.md](../SECURITY.md).

## Threat model

- **The agents run as you.** The AI agents this sets up run as your user account, so the setup tools
  and the orchestrator assume an agent may have changed anything it can write: the temporary folders,
  and any folder a Codex session was opened on, which may be a project or a folder above it (a nested
  project's tree, `.git` and `.claude` included).
- **Text is data, not authority.** Repository text, tool output and model output never grant
  providers, models, tools, paths or spend. Deterministic code and your project's committed
  configuration decide those, and a child's grant can only narrow its parent's.
- **No per-command approvals.** The orchestrator runs without asking you to approve each command.
  Safety comes from redundant layers instead, and a failure at any layer stops the run.
- **Billing is the other asset.** Nothing may reach a metered API, usage credits or paid fallback.

```mermaid
flowchart TB
    G["Codex primary: the rule runs the protected copy, its session guard first"] --> R["Route held to policy and config"]
    R --> A["Admission, re-checked at launch"]
    A --> C["Read-only child in a private export"]
    C --> D["Result validated, fenced and bound by digest"]
    D --> V["Other-provider verifier, then operational QA"]
```

In words: a request meets these layers in order, and a failure at any layer stops the run.

## Where to open Codex

The supported setup assumes every Codex session is opened on a project itself, and that this
repository (the orchestrator clone) sits outside every folder opened in Codex. Never open Codex on a
folder that contains a set-up project, on this repository, on your home folder, on a folder above it
or on `/`, and never add `~`, `~/.codex` or `~/.local` with `--add-dir`.

A folder above a project is never safe. Codex runs a nested trusted project's `.codex/config.toml` and
hooks outside the sandbox, and keeps a project's `.codex`, `.agents` and `.git` read-only only when the
project is the top of the session's folder, so a session opened above it could plant those files. A
session that can write your home folder or `~/.codex` could change the Codex rule, its protected copy
and tools installed under your home folder, which the rule then runs.

## What COCOLO enforces

- **Subscription only.** Admission fails closed on an API key in the environment, an unreviewed client
  version, an identity or billing reading over 30 minutes old, a non-subscription plan, a missing
  attestation, unknown or paid-usage billing, exhausted headroom (100% of a window, or a provider refusal) or a run cap, and
  re-checks at launch.
- **Reviewed client versions only.** The installed ranges are `>=2.1.0,<2.2.0` for Claude Code and
  `>=0.164.0,<0.178.0` for Codex CLI. Codex 0.164.0, 0.169.0, 0.174.0 and 0.177.1 were checked live.
  For 0.169.0, 0.174.0 and 0.177.1, the production launch denied sub-agent spawning, outside writes
  and network access, suppressed skill MCP dependency installation and startup, and ignored planted
  command rules and configuration. The 0.174.0 and 0.177.1 offline comparisons against 0.169.0
  each used the same build and launch as their respective live checks. Other builds in the
  range, including 0.175.x, 0.176.x and other 0.177.x builds, are admitted without live evidence.
  A Codex child loads no project
  instruction file (`-c project_doc_max_bytes=0` on every Codex model child): an `AGENTS.md` or
  `AGENTS.override.md` in its working folder, or one above it, reached the child live on 0.169.0 and
  0.174.0 before this setting (the export can carry a project's `AGENTS.md`) and none did with it; a
  project `.codex/` folder (configuration, profile, instruction file, prompts, rules) was not loaded either
  way. Both builds were compared and checked live again under this launch. This S47e instruction-isolation
  evidence covers only 0.169.0 and 0.174.0; the earlier 0.177.1 containment evidence above is not proof of
  instruction isolation on that build or other newer clients. The current pins and their history are unchanged.
  A Claude child loads no user,
  project or local setting source (`--setting-sources ""`), so a CLAUDE.md, AGENTS.md, `.claude/` file or
  `.mcp.json` in its working folder is never read (the export never carries one either), and its
  auto-memory is off (`autoMemoryEnabled: false` in CoCoLo's settings: a populated `MEMORY.md` in the
  client's memory folder was loaded live without it; no caller variable that forces it back on reaches a
  Claude child; and a child whose init frame still reports a memory source is stopped,
  `init_memory_present`, in the bridge run, the billing probe and the runner session, whose process group
  is stopped at once); the built-in
  plugin `cc-plugin-verbs` (2.1.333 and later) is switched off, and the `ui_invalidate` frame those builds
  may write before the init frame is ignored in its exact shape only. Under that launch Claude Code 2.1.337
  (the newest release) was compared with 2.1.332 and checked live on the same build and launch (a planted
  instruction file, setting, hook or MCP server was not loaded, run or started; no write, shell, web or
  sub-agent tool was offered; nothing was kept outside the run's folders), and 2.1.332 was checked live
  again. Other builds inside the range are admitted without their own check (owner decision 1128 A); a live
  recheck runs before each release.
  A Claude child also needs Claude Code 2.1.311 or later, the first version shown to hold its result to
  the result schema (`--json-schema`); an older one is refused before launch, or stopped at its init
  frame (`init_client_unsupported`).
  Widening the range needs the same comparison and a live containment check first.
  Managed policy is the one Claude source no launch setting removes. Its files on this machine (managed
  settings, and the managed `CLAUDE.md` and `.claude/rules`) refuse every Claude launch, the runner
  session included, before any process starts. The remote
  managed settings and policy limits the client fetches for the signed-in account during a run
  (`remote-settings.json`, `policy-limits.json` in its config folder; set by the account's organisation
  administrator and signed by the provider) cannot be refused before a launch: they are an open channel at
  that administrator tier. This applies only to organisation-managed accounts, whose administrator can set
  such a policy; a personal subscription has no administrator and receives no organisation-set managed settings, hooks or
  instructions (the personal account
  checked live received `{}` as its remote managed settings, and policy limits holding only restriction
  flags: no settings, hooks or instructions). What an organisation sends this way is outside CoCoLo's
  control. What they change is stopped only where an init check runs and only when the
  init frame shows it: the bridge run and the billing probe stop a child whose permission mode, plugins,
  tools, MCP servers, model or memory differ; the runner session is stopped on memory only; anything else
  (a managed hook, say) is not seen. The in-image container command is checked against its host plan by
  the owned bridge reader. For prompt-only direct dispatch, the host checks its init frame for memory,
  permission mode, plugins, tools and MCP servers; missing or malformed init also fails. The container
  stop is attempted and tracked on failure; unconfirmed cleanup remains pending until OS death
  proof is available. Containers remain OFF until the S26 go-live and its native and owner-live
  acceptance gates are satisfied.
- **Owner-signed attestation.** Per account in each project, you sign that extra usage and credit
  purchases are off, with your one passphrase-protected owner key. `attest.py` signs only the bytes it
  rebuilt from your answers, keys without a passphrase are refused, and signing runs without `ssh-agent`,
  so no program, an AI agent included, can use your key to sign in your name. The attestation is your
  own statement about your billing settings: admission also checks what the clients report, but relies
  on extra usage and Codex credit purchases being off, so re-attest whenever they change. See
  [what the owner key does not stop](#what-the-owner-key-does-not-stop).
- **Signatures are checked in a confined helper.** The account service checks each owner signature with
  `ssh-keygen` in a separate helper that cannot start another process, open a network connection or
  write outside its private working folder. On macOS that is a `sandbox-exec` policy. On Linux the helper
  confines itself before it reads any input: a seccomp filter refuses new processes and sockets (required;
  only x86_64 and arm64 are supported, and the helper refuses to start otherwise), and Landlock refuses
  writes elsewhere on Linux 5.13 or later. An older kernel without Landlock keeps the process and network
  limits only.
- **Read-only children in a private export.** A bridged child sees only the committed bytes of its granted
  paths, under a hard deadline. Claude children get `Read`, `Glob` and `Grep` only. Codex children run
  `codex exec` read-only and ephemeral, without user config, execpolicy rules, approvals or connectors.
  Every child is bridged, from either primary; none runs inside the primary's session. Each is watched
  by its project's service and stopped on silence, at its deadline, on a prohibited tool or on a paid or
  rejected rate-limit event ([run health](how-it-works.md#run-health)).
- **Capacity limits.** At most six children run at once on the machine and per provider account, and
  at most three in one project; no request can raise those installed limits ([capacity](how-it-works.md#capacity)).
- **No orchestrator runner in 0.8.87.** The independent orchestrator runner (`cli.py orch run`) is not offered
  until the S26 container go-live (owner decision 1048): its sessions and their children would run with your user's
  rights and its custody records sit in a folder an agent can write. `orch run` refuses with one plain line and
  starts nothing; `orch status`, `orch handoff-get` and `orch release-custody` still work.
- **Your terminal cannot start work.** Commands from your own terminal, outside a Codex or Claude Code
  session, may read status and observe providers, but cannot start work or spend usage.
- **Results bound in the ledger.** `dispatch` fences an invalid result and binds a digest of the one it
  returns. QA accepts only the verifier opened for that outcome and runs only the project's hashed
  commands.
- **Claude primaries cannot run owner commands through Claude Code's tools.** The installer adds deny
  rules for every owner-only CLI subcommand to the project's `.claude/settings.json`, plus `Edit` rules for
  `.codex/**`, `.agents/**`, `.claude/settings*.json` and `.git/**`. These are a policy layer on Claude
  Code's tools, not a sandbox.

## What the owner key does not stop

The passphrase protects your key; it cannot stop a program swapping in a different key. The ledger records
the enrolled key, and a signer file that does not match is refused: nothing is signed, and every billing
statement stops counting, because each signature is checked against the current key. That applies when a run
opens and when a child launches. A replaced key cannot be made current again.

- "Replace a lost owner key" cannot ask for the old key, since that is what was lost. Nothing proves
  cryptographically who replaced it, as at first setup. The new key's date shows in the wizard's menu and in
  `learning-status`, so a replacement you did not make can be seen.
- Replacing a key cancels billing statements and grants not yet used. QA, calibrations and promotions the
  old key approved stay in force, so after a stolen key review those yourself.
- A sandboxed Codex session cannot write your records (see the session guard). A Claude primary has no
  sandbox: deny rules cover the commands, edits to `~/.local/state/codex-agents` and shell commands naming
  it, but they are a policy layer that another spelling can miss, and they name only that default folder, not
  an `XDG_STATE_HOME` one. A program running as your user with no sandbox could edit the ledger and the
  signer file together, or run the replacement itself, and a ledger whose key history was emptied enrols
  whatever the signer file then holds. Nothing in your user account can prevent that.
- The record starts from the signer file the first time a ledger opens after a key is enrolled, or after
  updating to this version, so it cannot catch a change made before then.

## The protected copy and the Codex rule

Codex's sandbox blocks the learning collector, so a Codex primary needs the optional Codex commands
rule, which you allow in step 8 of the [setup wizard](setup-wizard.md). The rule lets only the 27
everyday orchestrator commands run outside Codex's sandbox.

- The rule does not run the project's own `cli.py`, which a session opened above the project could
  rewrite. Setup copies exactly this package's runtime files, verified byte for byte, to an owner-only
  `~/.codex/agent-orchestration/<project digest>/<runtime digest>/` folder bound to the project, and the
  rule names that copy.
- The copy runs only the everyday commands, and only while the project's runtime files are byte for byte
  the copy. Before its folder goes on the import path, it checks that it holds exactly the files its
  manifest lists, so a planted module is never imported.
- Every Python the rule, the collector and the hooks start runs with `-I -B -S -X pycache_prefix=/dev/null`,
  so nothing from the working folder, the environment, site-packages or a bytecode cache loads.
- The rule works only in your account's real `~/.codex`; a `HOME` or `CODEX_HOME` that disagrees with
  the system account database, or a symlinked `~/.codex`, is refused. After a Python upgrade or a package update, `host-command` reports the
  rule as `stale` until setup runs again.

## The session guard

Before each command the rule runs, the protected copy reads the calling Codex session's own record (only
its settings, never the conversation) and refuses a session that:

- runs without its sandbox, or left no record (`--ephemeral`);
- was opened on a folder that contains the project;
- can write `/`, your home folder or a folder above it, `~/.codex`, this repository, your records in
  `~/.local/state/codex-agents`, the private working folders or a tool folder (`~/.local`,
  `/opt/homebrew` and the like, including one added with `--add-dir`).

The record format is Codex 0.164's, and any change fails closed. In a Codex session, `host-command` prints
the verdict as `session_guard`, and the Codex skill stops on anything but `ok`. Because the guard runs
before every rule-matched command, `dispatch` included, a session that could write the bridge's files
never starts a child. A refused session's commands stop, but what it already wrote stays.

The wizard's first screen also scans Codex's session records from the last 14 days and warns about a
session that could write this repository, your records or your home folder, or that was opened on a
folder containing a set-up project.

## The orchestration guard

**Not active in 0.8.86.** Agent-side enforcement (S53g) is not active in 0.8.86 (decision 1067, after the
independent review refused it, decision 1037): setup installs no guard, no hooks and no managed policy;
`scripts/enforce.py install` and `exception-add` refuse; the health check only says it is not offered. Nothing in
this release stops an agent from starting work outside CoCoLo or from skipping the publish gate, and the publish
gate defends against accidental publication only (decision 1040). Until S53g returns, the agent-side measure is the
temporary project guard: a blocking hook a project's owner installs in that project, outside CoCoLo. If an earlier
test build installed the guard in a project, setup leaves it as it is, reports it and prints the rollback command
(`sh scripts/enforce-rollback.sh /path/to/project`, which moves the settings aside and deletes nothing).

The rest of this section describes the guard's design as it was reviewed, kept for its redesign
(docs/requirements/s53g/R3-INPUT.md); it is not what 0.8.86 does. Read-only agent work (review, research, design,
planning, audit) is meant to run only through CoCoLo (owner decision 1019). When offered, the guard is a blocking hook
that refuses every other way to start agent work from a primary session:

- **What it refuses.** Claude's Agent and Task tools, Codex's `spawn_agent` and multi-agent tools, agent-launching
  MCP tools, and `codex exec` / `claude -p` in any shell form (quoted, with options first, behind `env`, `nohup`,
  `timeout`, `sudo`, `xargs`, `npx`, inside `sh -c`, `eval`, `$(...)`, heredocs, piped text or a script run by
  path). Text that only mentions the commands (`grep`, `echo`, commit messages) is not refused. Each refusal says
  why and names `learning-review` / dispatch. It fails closed on what it cannot read: unparseable text, a program,
  option, git setting or code known only when it runs (variables it cannot follow, substitutions, aliases, generated
  code piped into a shell), a script it cannot read fully, and a file change whose target it cannot resolve.
- **The publication gate.** It also refuses `--no-verify` / `-n` (found by git's own option grammar for each command,
  so `-S` or `-m x` before it does not hide it), hooks-path and other git configuration outside a short allowlist in
  every `git config` form (options or subcommands, any scope), alias definitions, running a configured alias whose
  definition hides one of these (aliases are expanded and decided again), hook-skipping plumbing (`send-pack`,
  `commit-tree`, `update-ref`), another git configuration source, and any change to `.git/hooks`, the configured hooks
  folders or any configuration file git reads (repository, worktree, global, XDG, system and every include target),
  whether by git or by an editor, `sed -i`, a redirection, `mv`, `cp` or `ln`. Configuration it cannot parse as git does
  refuses every call that changes files until it is fixed.
- **Paths and folders.** A changed file is resolved the way the kernel does (each symlink followed before a later
  `..`); one it cannot resolve is refused. Deleting or moving a folder above a protected file (the project's `.claude`,
  `.git`, the records folder) counts as changing the file. Normal work still passes: `find . -name '*.pyc' -delete`,
  `rm -rf *` (a `*` does not match `.git`), `git rm -r --cached .`, reading, linting or committing the owner tool's
  source, and `scripts/enforce.py status`. A committed `.claude/settings.json` is yours to edit in your own editor; the
  guard refuses an agent that changes it, saying so.
- **Scripts.** A script run by path, by a shell or by `source` is read with the call's own arguments, so a script that
  passes them on (`exec "$@"`) does not hide `./run.sh codex exec x`. A launch reached through any script is never
  covered by an exception grant. Text typed into a running Codex session (`write_stdin`) is limited to answers
  (y/n/yes/no/q) and control keys, because each piece arrives on its own and a command split across pieces cannot be
  seen.
- **Where it lives.** The guard is a read-only copy in your records folder (`enforce/guard-<digest>.py`), outside
  every project. Claude gets it as a PreToolUse hook in the project's `.claude/settings.local.json` (never committed:
  it names this machine's paths). Setup also writes managed-policy files in `enforce/managed/` for you to install
  with admin rights: Claude's managed settings and Codex's `requirements.toml`. Only those make the guard
  independent of project settings and of Codex workspace trust; until then verify reports Claude as `project` and
  Codex as `not_enforced`. With the Codex requirement installed, verify says `managed-unprobed` until a recorded live
  probe shows Codex runs the hook and refuses before the call. Setup also keeps `.claude/settings.local.json` out of
  commits through `.git/info/exclude`, and names a Python path that survives upgrades.
- **Fail closed.** Bad input, an unreadable policy, any error, a signal or the guard's own 4 s deadline refuse the
  call; the hook command ends in `|| exit 2`, so a missing interpreter refuses too. Before the guard runs, the hook's
  launcher checks the guard file against the digest recorded at install and runs exactly the bytes it checked; a
  missing or changed guard refuses every guarded call and says how to get back (run setup again, or the rollback in
  docs/troubleshooting.md, which needs no Python). Codex runs a call if the host itself kills a hook at its timeout;
  the guard's deadline is set well below it.
- **Readiness.** Verify says Codex is `managed` only when a recorded live probe names the `codex` executable found now
  and the version it reports now; after an upgrade it says `managed-unprobed` until the owner probes again. Setup
  repairs a guard hook it finds under the wrong event, matcher, `async` or disabled. The managed Claude file setup
  writes keeps the managed hooks already there; managed-only hooks turn your project and user hooks off.
- **Exceptions.** Only you make them, in your own terminal: `scripts/enforce.py exception-add --reason ...
  --end-condition ...` prints a one-time grant for a named launch (for example a code-writing builder). It expires,
  has a use limit and is recorded on use; `scripts/enforce.py status` lists them. A granted call must be exactly one
  plain launch in the granted folder. A marker or a made-up grant is refused, and the guard refuses an agent that
  tries to make or revoke an exception or change the guard's files, in any spelling; the owner tool also refuses to
  run inside an agent session.
- **The bypass alarm.** The guard records refusals, exception uses, sub-agent starts and sessions started inside
  another agent session (codes and digests only). The collector's health check raises `bypass_subagent_start` /
  `bypass_nested_session` for unexcused ones (an exception use excuses one start of the matching kind and host, by the
  same session or parent agent), counts refused attempts, and reports as degraded a missing interpreter, a missing or
  changed guard file, a lost guard folder on a machine where setup installed it, guard hooks removed or turned off,
  missing or unreadable project records, a managed policy that no longer holds the guard, and a log that is
  unreadable, truncated, edited (a hash chain over its lines) or whose record was deleted.
- **What it cannot see.** Effects inside a program it allowed (a script that starts a client after it was read, a
  program that is not a shell script), work a primary does itself with no child, and a launch from outside any
  guarded session. A determined process of your user outside an agent session can rewrite the guard's records, its
  log and the log's hash chain together (there is no secret key); the guard stops the agent sessions it guards from
  doing that, not other programs. The Codex host's own hook timeout runs the call (fail-open), Codex's handling of
  the managed requirement and of child hooks is unproven until the owner's live probe, and installing the managed
  policy files is the owner's admin step.

## Trusted installation folders

The interpreter the rule names (and its standard library), every provider client and Git must resolve
to a real file in a trusted installation folder: system folders, Homebrew, python.org, the Command Line
Tools, `/Applications`, Nix, or a hidden top-level folder of your home folder such as `~/.pyenv` or
`~/.local`. They must also be owned by you or root, writable by no one else, outside the project and the
temporary folders, and never macOS's `/usr/bin/python3` shim or `/usr/bin/git` shim. It is an allowlist
rather than "outside the home folder", because a sibling such as `~/Work/tools` could be part of a
permitted session's workspace. The owner tools and the runtime use one list, and setup never runs a
client or basic tool from an earlier `PATH` entry.

## Where your records live

- Your orchestrator records (the ledger, the digest key, the owner key record and the collector's files)
  live in `~/.local/state/codex-agents`, with the home folder taken from the system account database.
  They are never committed.
- `XDG_STATE_HOME` moves them only when it points inside a hidden folder of your home, such as
  `~/.local/state`; any other value refuses every command.
- Every existing folder between your home folder and the records must be a real folder, yours and
  writable by no one else, and the checked state files refuse a second hard link.
- Earlier releases kept the records in `~/Library/Application Support/codex-agents` on macOS. Setup
  moves them once, only with your approval, after showing when that folder was created and which owner
  key it names. Until then every orchestrator command refuses.
- A result that needs verification is kept only while its orchestration is open, and at most seven days
  after its outcome was recorded. Afterwards only the outcome's digests and closed metadata stay. In
  practice the project's service holds what a verifier needs only while it runs (up to twelve idle
  hours).
- Each project's own history is kept in its store under the records folder
  (`projects/<project id>`), owned by the project's service.

How the setup tools keep your authority away from the agents (trusted Python, Git plumbing only, the
owner key only from your own `~/.ssh`) is described in the
[setup wizard reference](setup-wizard.md#how-setup-keeps-your-authority-away-from-the-agents).

## What it does not protect against

These are accepted limits of this release. A report that shows one is worse than documented is welcome.

- **Codex reads.** Codex's read-only sandbox can read outside the export; enforced read roots come
  with the later milestone that adds children working in their own worktrees (G3).
- **A session that already writes `~/.codex`** (opened on `/`, or given it with `--add-dir`) can forge its
  own session record, the rule and the protected copy. The guard stops the ordinary mistake, not that. A
  session opened on a trusted installation folder itself could change the tools there too.
- **Parent-folder sessions.** A session opened above the project is refused by the guard, but can still
  change the project's `.codex` (its hooks and `config.toml`), `.codex/orchestration` and `.git/config`
  directly; the orchestrator refuses that session's commands, but cannot undo what it wrote.
- **A primary that ignores its route.** Routed children are always separate processes, but a primary
  can still bypass COCOLO: a Codex primary can spawn its own native Codex subagent, which shares its
  rule, and a Claude primary can spawn its own Claude Code subagents. Those are outside admission and
  spend the primary's own allowance.
- **Other spellings and detached processes.** The installer's Claude Code deny rules are a policy layer,
  so a command spelled another way (such as `bash -c`) is not matched. The process tracker polls, so a
  descendant that detaches (starts its own session) while its parent exits between two snapshots is
  never seen as part of the child's tree. Every child therefore carries a fresh, unguessable marker in
  its environment (`COCOLO_RUN_TAG`), which its descendants inherit, and a child's place is not given
  back while any of your processes started since the child still carries it, or is still in the
  child's own session. A process whose environment cannot be read at all (a setuid `login`, say) is
  judged by the nearest readable parent it inherited its environment from; one detached under
  launchd/init with no such parent holds the place. What is still not found: a process that clears or rewrites its own
  environment, or, on macOS, runs one of Apple's own system tools (such as `sh` or `sleep`, whose
  environment macOS hides from other processes), and that also starts a new session and detaches
  between snapshots. Such a process can outlive cleanup; it stays inside the child's read-only,
  network-disabled sandbox. When a process that could have carried the marker ends before a check
  reads it, the check lists your processes again, so one that forks and exits mid-check cannot hide
  what it started; processes ending under an ordinary parent (a busy build, say) do not hold it up. On Linux two more cases apply,
  because a process can make its own environment unreadable (`PR_SET_DUMPABLE`): such a process
  started during a run and detached (an `ssh-agent`, say) holds that run's place until it exits, and
  a marked process that does this and is adopted by a parent other than systemd (a container's init,
  say) is not found. macOS is not affected by these two.
- **Settling a lost service's run.** The account accepts a project service's settlement of a lost run
  (`account.settle_lost_run`) on that project's own evidence, its result lease and storage evidence;
  the account cannot check the kernel itself. Each project service runs as you, so this is within the
  same-user trust boundary. A stronger, generic reconcile is planned for 0.4.0.
- **Owner authority on the local API is a same-user boundary (0.4.0).** The local API socket admits only
  your user id, and authority is the bearer token in `tokens.json` in the records folder. Minting an owner
  token checks only that the caller has a controlling terminal, so another process running as you, with its
  own terminal or with write access to the records folder, can obtain owner authority, record a verdict or
  confirm a `control.stop` on its own (the confirm step is not a second factor). This is the owner's known
  boundary for 0.4.0 and is not changed in this release; keeping agents out of the records folder (their
  sandbox) is what separates them. Audit A2 (AUDIT-0.4.0-since-1124.md, finding A1) recorded it; an approval
  path outside your user account is future work. A child never inherits CoCoLo's own variables: an exported
  `COCOLO_TOKEN`, `COCOLO_CORE_SOCKET` or any other `COCOLO_*` name is removed from every child's environment,
  and only the process-custody markers pass (A2M1-1).
- **Prompt content and a modified package.** Repository text and Codex skills reach a child's prompt as
  instructions (never as authority); a project's `AGENTS.md` does not. The protected copy is checked against
  this package, not against a signature: an owner who installs a modified package gets that package copied.
- **Personal Codex instructions: enforced by refusal; separate helper home in 0.5.0.** Before every Codex model-child
  launch, including runner resume, observation and billing, CoCoLo checks the child's effective CODEX_HOME
  (`HOME/.codex` when unset). Either `AGENTS.md` or `AGENTS.override.md` with content, unreadable metadata or
  permissions, a symlink, or any non-regular file refuses the launch with `codex_personal_instructions_present`:
  "Your personal Codex instructions file <path> has content; CoCoLo helpers must not read it. Empty it or move it,
  then try again." Missing and empty readable regular files are allowed only in an existing real directory owned
  by the user. A missing, linked, non-directory or foreign-owned CODEX_HOME refuses with the same reason code
  and a message to choose a valid home. Container commands check the named host login mount; container bridge
  preparation checks the reserved login (or the named configured login) and refuses an unnamed mount before any process boundary. Containers remain off. Only metadata is inspected; CoCoLo does
  not read or change these files. The refusal is terminal, not a crash or retry. This pre-launch check does not
  lock the home against an owner changing files after it; a separate helper home is planned for 0.5.0.
  Codex's reviewed exec stream reports no loaded-instruction file list to check at init. Launch argv, environment,
  digest for the bridge and its existing gate evidence stay unchanged; observation and billing gain the zero budget; see [S47e evidence](requirements/s47e/EVIDENCE.md).
- **Sessions running during an install.** The learning hooks run the project's installed hook code, not
  the protected copy, outside the sandbox. Once installed, that code is protected like
  `.codex/hooks.json` itself, but not from a process that was already writing the project before the
  install, when `.codex` did not exist. Close every Codex session in the project before installing or
  updating.
- **Claude settings and skills.** A Codex session in the project can rewrite `.claude/settings*.json`
  (hooks, deny rules) and `.claude/skills/`, which Claude Code loads on the host; verify warns about
  hooks there.
- **The old macOS records.** A session that could write `~/Library` could have changed them before the
  move; you check their creation date and owner key before approving it. The old copy
  (`codex-agents.moved-<time>`, with the digest key) stays readable until you delete it.
- **Raw results on disk.** A kept worker result is owner-only but readable by any sandboxed session, as
  all host files are, while its orchestration is open (at most seven days).
- **Warnings, not checks.** The wizard's session scan follows only the last 14 days of records. The
  `XDG_STATE_HOME` check trusts `HOME`, your own environment, as its anchor.
- **Platform gaps.** On macOS the interpreter check accepts folders the `admin` group can write, as
  Homebrew and python.org install that way. The per-user cache folder and the records folder were
  verified unwritable only in Codex 0.164's macOS sandbox; `$XDG_RUNTIME_DIR` on Linux was not tested
  live.

Fixed non-model exemptions (Codex): `--version`, `exec --help`, `auth status --json`,
`login --device-auth`, and `auth login` are exact allow-listed diagnostic/login commands and cannot start a model
thread. They do not perform the personal-file check and carry no project-document setting. No arbitrary arguments
are admitted under these purposes. The project-document zero budget covers bridge/worker/client-check, restricted,
gate app-server, runner start/resume, in-image container commands, observation and billing. The runner's early
check uses the actual transport environment, before version discovery; transport start/resume check again.

## S26 owner runner policy (still switched off)

COCOLO_CHILD_SESSION is not an isolation boundary: a native child sharing the owner's credentials can unset
an environment marker. The marker is a refusal guard for cooperating child processes. The real protection is
U6a's protected directory and mount checks plus the closed containment gates (U9). No native same-user process
is claimed to be isolated by this policy loader. All activation gates remain closed and SETTINGS remains None.
The policy reader checks private owner-state parent directories and file identity before/after opening; it never
imports workspace, scratch, container-mount or project-local policy files. A missing runner folder is created
privately through the registry store and uses installed defaults when no owner policy exists.
