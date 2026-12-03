# Provider argv audit — owner 927

Audited the adapters, `bridge.py`, `codex_gate.py`, `project_driver.py`,
`owned_execution.py`, `container_launch.py`, `login_store.py`, `client_check.py`,
`codex_worker.py`, verifier dispatch and project QA paths. Searches included
`child_prompt`, `prompt`, `Popen`, `subprocess`, `argv`, `arguments`, `-p`, and
`--print` (including the hidden native package).

Task text moved:

- Codex bridge: `runtime.child_prompt(...)` now goes to bounded UTF-8 stdin; argv
  ends with `-`. `codex_runner.CodexTransport.argv_for/_launch` already uses
  `exec --json -` and `ProcGroup.feed` (write all, then EOF).
- Claude bridge: one `{'type':'user','message':{'role':'user','content':task}}`
  JSON line then EOF. `claude_runner.ClaudeTransport.argv_for/_write` is the repo
  evidence for `-p --input-format stream-json --output-format stream-json
  --verbose` and this exact user-message shape. All previous bridge flags remain.
- Both `container_command(request)` factories: separate `container_stdin(request)`
  returns the same bounded input. `ChildPlan` and `ContainerSpec` carry the bytes
  privately. A guarded `podman exec --interactive` writes a 0600 file in the
  container's existing private `/tmp` tmpfs before its existing start gate opens;
  the provider inherits that file as stdin. No additional mount or task-bearing
  podman argv/env is introduced. Failed delivery keeps the gate closed and uses
  the existing cleanup/refusal path. Owned bridge launches pass input to this
  same path; their output follower receives DEVNULL stdin.
- Claude `gated_command`/`GatedLaunch.spawn`: task removed from argv, one bounded
  stream-json message in an inherited temporary stdin file. All checked settings,
  cwd and environment are revalidated as before. Parent closes its descriptor
  after spawn; the child sees EOF at the end of the file.

Already stdin:

- Codex `codex_gate.open_session`: fixed `app-server --listen stdio://` argv;
  task is the `turn/start` RPC `input[].text`. Existing 65,536-byte bound remains.
- Codex and Claude runner transports: prompt goes through their stdin writers;
  thread UUID, model, effort and configured executable/options remain argv.
- Verifier/QA and worker/client-check launches: workers carry assignment data
  over their existing framed stdin transport, then use the same adapter bridge
  methods. `project_driver` has no separate provider prompt launch. QA check
  commands are protected executable checks, not provider task prompts.

Other owner-influenced argv values retained (not task text): admitted model and
effort, nominal turn count, checked executable, private cwd/export/schema/result/
settings/system-prompt paths, and explicitly configured runner executable/options.
Codex `-c developer_instructions` remains the verified installed role text as
required. Claude schema is package/generated contract text. Both Claude billing
probe builders retain the fixed package constant `PROBE_PROMPT = 'Reply with the
single word OK.'`; it has no owner input.

No literal EV-15 identifier or dedicated argv prompt-size check exists at this
base. `MAX_STDIN_BYTES = 1_048_576` bounds the actual transmitted bytes (including
Claude's JSON framing) before launch; UTF-8, framing expansion, invalid surrogate,
exact-bound and over-bound cases are checked. Container-side input is bounded
again. No existing assignment/RPC/worker/output limits were removed.
