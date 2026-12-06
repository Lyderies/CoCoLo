# Getting started

This walks you from a fresh clone of COCOLO to a first routed review in one project. It takes one run of
the setup wizard and one request in Claude Code or Codex.

## 1. Check the requirements

- **System:** macOS, or Linux (WSL counts) without operational QA yet. Windows is not supported.
- **Git:** from the Command Line Tools, Xcode or Homebrew (`/usr/bin/git` on Linux).
- **Python:** 3.14 or later from a trusted install such as Homebrew or python.org, first on `PATH`. Not a
  virtual environment, and not macOS's `/usr/bin/python3` shim.
- **Clients:** Claude Code 2.1.0 to 2.1.x (below 2.2.0), Codex CLI 0.164.0 to 0.174.x, or both, signed in with their
  subscriptions. Other versions are refused until they have been reviewed.
- **No API keys:** `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` must not be set.

## 2. Get CoCoLo

**The usual way: one download.** Download the one file for your computer, unpack it somewhere outside every
folder you open in Codex, and run `./cocolo` from the unpacked folder. Never open Codex on that folder.
`cocolo` starts setup for you the first time (steps 3 and 4 below happen inside it), opens your project's home
screen when it is done, and on later starts opens the project straight away. If your project has an older
CoCoLo than the download, the first screen says so and waits for your Enter before it updates anything.
Skip to step 3.

**Or from source.** Clone it somewhere outside every folder you open in Codex. You will only ever run
`./setup.sh` from it; never open Codex on it.

```sh
git clone https://github.com/Lyderies/cocolo.git
cd cocolo
```

## 3. Prepare the operational checks

A project that has never been set up needs an `operational-checks.json`. It names the exact test and
security commands, with their hashes, that operational QA may run, and it cannot be guessed. Follow the
short [recipe](manual-setup.md#operational-checks): two small wrapper scripts, committed in the project,
and their hashes. The recipe writes the file beside the project; the wizard asks for its path.

## 4. Run the wizard

Close every Codex session in the project first. If you used the download, `./cocolo` has already started this
wizard for you and you can follow the steps below. From source, run this from the root of the repository:

```sh
./setup.sh /path/to/project
```

Use the arrow keys, Enter and Space; `?` shows what ran in the current step, and `q` quits. The next
time you run it, projects you set up before are offered in a list.

| Step | What it does |
|---|---|
| 1. Checks | The OS, Git, a trusted Python, both sign-ins, no API key, and recent Codex sessions that could write too much |
| 2. Project | Picks the project (top of a Git working tree) and previews the install; changes nothing |
| 3. Providers | Codex children, Claude children and models, and whether Codex sessions may start Claude children |
| 4. Install | Installs, writes `provider-routing.json`, offers to commit only the changed files (never pushed), verifies |
| 5. Collector | Registers the project with the local learning collector and starts it. It asks first if your records need moving to `~/.local/state/codex-agents` (macOS, once) or upgrading from release 0.2.x |
| 6. Billing | Hands the terminal to `attest.py`, which only you can complete |
| 7. Profile | Only if Codex sessions may start Claude children: the `codex -p orchestrator` profile, network on |
| 8. Commands | Only if Codex sessions orchestrate the project: the Codex commands rule and its protected copy |
| 9. Done | A line per step, how to start in each client, and the remove command |

Two steps need you:

- **Hooks (step 4).** When the step says so, open `/hooks` in Codex and trust the orchestrator's learning
  hooks. Codex trusts hooks by hash, and setup never writes that trust.
- **Billing (step 6).** You confirm that each account cannot be charged beyond its subscription, and sign
  that with your passphrase-protected owner key. No child runs until you do.

For Codex sessions, allow the commands rule in step 8: the default there is "No, not now", so press Down
once to "Yes, allow these commands" before Enter. Every step is described in the
[setup wizard reference](setup-wizard.md).

## 5. Open the project in the right place

Open Codex on the project itself, never on a folder above it.

```mermaid
flowchart TB
    H["Home folder, a folder above it, or /: never"] --> F["A folder holding several projects: never"]
    H --> S["This repository: only for ./setup.sh, outside every Codex workspace"]
    F --> A["Project A: open Codex here"]
    F --> B["Project B: open Codex here"]
```

In words: open Codex on each project itself; never on a folder that contains a set-up project, this
repository, the home folder, a folder above it or `/`. Never add `~`, `~/.codex` or `~/.local` with
`--add-dir` either. The [security model](security-model.md#where-to-open-codex) explains why.

## 6. Ask for a first routed review

- **Claude Code:** open the project and ask: "Use the agent-orchestration skill to have the routed
  reviewer check the error handling in `src/`."
- **Codex:** from your own terminal, in the project's folder, start `codex -p orchestrator` (if step 7
  created the profile) or `codex`, and ask for the `orchestrate-agents` skill with the same request.

The primary routes the task, opens the run, starts a read-only child, has the result verified, runs your
operational checks and reports back. While the child runs you can ask the primary how it is doing, or
ask it to stop the child. If something is refused, the answer carries a `reason_code`; see
[troubleshooting](troubleshooting.md).

## Next

- [Using it](using-it.md) for day-to-day use.
- [How it works](how-it-works.md) for what happened in that run.
- [Security model](security-model.md) for what is and is not protected.
