# Primary live probe

From this worktree, with the primary's native provider access:

```sh
~/Code/temp/cocolo-tfvenv/bin/python -B scripts/probe_prompt_stdin.py
```

Optional `--provider codex` / `--provider claude`, `--codex-model MODEL`, and
`--claude-model MODEL` select a client/model. Defaults are `gpt-6.1-sol` and
`claude-sonnet-5-5`, low effort. Each provider has a 120-second deadline.

The script calls each adapter's `bridge_launch` (the same builder as its actual
bridge run), uses the real strict result schema, and asks: “Reply with the word
PROBE-OK” in the result summary. It runs in a fresh private temp export. Settings,
schema, output, HOME, provider config directories and TMPDIR are temporary;
credential files are copied into that temporary HOME, never changed in place.
macOS Claude can read the account keychain via USER/LOGNAME, as the repository's
client environment requires. No owner project, CoCoLo state or admission records
are opened for writing. Temp files are removed on return.

Only one short line is printed per provider, for example:

```text
codex: exit=0 PROBE-OK=true ps_marker=false abort=none
```

`ps_marker` checks the unique task marker in `ps -o args= -p PID` repeatedly while
the provider is running. `unknown` means no command-line sample was readable and
fails the probe. The overall exit status is zero only when both selected
providers exit zero, return PROBE-OK in a final message/structured result, have
at least one ps sample, and never expose the marker. Provider output, arguments,
exception text and credentials are never printed. Normal bridge process-tree,
watchdog, stream/line byte bounds and deadline cleanup remain active.

The sandbox builder has not run live providers. An authentication failure from
an isolated temporary HOME is a failed live check and must not be reported as
stdin compatibility evidence. The primary records its actual result here.
