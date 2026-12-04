# Contributing

Thanks for your interest. Please open an issue before sending a pull request, so we can agree on the
change first. Report security problems privately as described in [SECURITY.md](SECURITY.md), never in a
public issue.

## Branches

- `main` holds releases only.
- `version/<semver>` is where development for the next release happens. Each one is cut from `main`.
- `feature/<name>` branches come off the current version branch and merge back into it once their checks
  and any required review pass.
- The owner merges a version branch into `main` after the full regression run and CI pass.
- `main` is protected by a ruleset: changes only through pull requests, one approving review (admins
  may bypass), every review conversation resolved, the branch up to date with `main`, and these checks
  passing: `checks`, `unit (ubuntu-latest)`, `unit (macos-latest)` and `integration (1)` to
  `integration (6)`. No force push and no deletion. Release tags (`v*`) cannot be moved or deleted.
  Changing the number of integration shards in `.github/workflows/ci.yml` means changing the
  ruleset's required checks too.
- `planning` is a separate branch, with no shared history, for plans, design working documents and
  research. See [Planning material](#planning-material).

## Checks

Turn on the repository's hooks once, then run the checks before every pull request:

```sh
git config core.hooksPath .githooks          # enables pre-commit and pre-push in this checkout
python3 -I scripts/install-publish-hook.py --set-hooks-path   # owner, once: the protected pre-push gate
python3 scripts/check_identifiers.py         # scan tracked files
ruff check .
python3 scripts/parallel_tests.py            # all three suites, in parallel
```

CI runs the identifier guard and Ruff, then the tests by stage: a pull request runs the unit tests on
Linux and macOS and the integration tests on Linux; `main`, tags and a nightly run add the end-to-end
tests on both systems and the integration tests on macOS. The integration tests run in six shards,
balanced by `scripts/test-timings.json`, each at half the runner's cores
(`parallel_tests.py --shard K/6`). Measured on GitHub's runners (November 2026), a pull request's
checks take about 4 minutes, its slowest shard about 2 to 5 minutes. A failing shard uploads its failed
units' logs as an artifact for 7 days.

`python3 -B scripts/parallel_tests.py` runs all three suites in parallel and prints one summary; a
failed unit's log tail is shown. Never run them one after another except to debug: that takes over half
an hour. Every test module has a stage in `scripts/test-stages.json`: `unit` (no process, socket or
sleep; a unit test that does one fails), `integration` (real services, children, sockets, git,
sandboxes) or `e2e` (the setup wizard and the installer run as programs). `--stage unit` runs only the
unit tests, in seconds. While working, run only the modules you touched, for example
`python3 scripts/parallel_tests.py --module codex:tests.test_bridge --module root:test_install`, then
`python3 -B scripts/parallel_tests.py --affected BASE` (modules whose recorded dependencies changed since
BASE; see TESTING-framework.md for the coverage map). Locally, time budgets are only reported
(`OVER BUDGET (report-only)`); CI enforces them with `--enforce-budgets`. A new
module needs a stage; `python3 scripts/measure_test_behaviour.py` measures what each module does and
proposes one.

- Every runtime change needs a Codex package version bump and an entry in
  `packages/codex-agents/runtime-releases.json`.
- Changes to authority, containment or billing logic need an independent security review before
  release, recorded in the CHANGELOG. Everything else needs tests, Ruff and a clean identifier scan.
- Describe user-visible changes in [CHANGELOG.md](CHANGELOG.md).
- Before opening a release pull request from `version/*` to `main`, try that release on a real
  install from its `version/*` branch. Record what ran and its results; unit tests and a disposable
  install alone do not satisfy this release gate.
- The release-end gate also runs the release-gate replays (soak layer, not in local full runs):
  `python -B scripts/parallel_tests.py --profile soak --module codex:tests.test_reply_shape_live`
  (see TESTING-framework.md).

## No identifiers

This repository is public. Never commit personal names, email addresses, hostnames, home paths or
machine pins, and keep run records and ledgers out of it (they live in `~/.local/state/codex-agents`).
Commit with a GitHub `noreply` address.

`scripts/check_identifiers.py` scans the files git lists (tracked files, plus untracked files no `.gitignore`
ignores), and the pre-commit hook scans staged content and your commit identity. Operational QA scans the same
list through `scripts/qa-security.template`. Findings report only a category, path and line, never the matched
text; a file name that holds a value prints as `[redacted]`, and a file the scan cannot read is a refusal, never a skip. Only exact placeholder accounts such as `/Users/x`
are allowed. Terms specific
to you can go in a private denylist outside the repository, one per line:
`~/.config/codex-claude-agent-orchestration/identifier-denylist.txt`, or the file `$AO_IDENTIFIER_DENYLIST`
names.

The `pre-commit` hook checks staged content and the configured commit identity. The `pre-push` hook is the
pre-publication gate: it runs `check_identifiers.py --range BASE..HEAD --require-denylist` for each updated ref,
using the remote's old object ID and the pushed new object ID, before anything leaves your machine. It scans
every commit's added lines, so a later scrub or deletion cannot hide a leak. New refs scan all reachable
history; deleted refs have no new commits. Missing history or an unreadable policy refuses the push. Findings
report the commit, safe file path, line and category, never a matched value. The range scan also checks all
commit and tag message text (signature blocks included: they are not verified, so they are scanned like any
text), every header value except valid object IDs and object types, author, committer and tagger names and
emails, an annotated tag at the head, and the pushed ref name (`--ref`). Raw-evidence paths match regardless
of case. A legacy file that already matches a raw-evidence path may only lose lines: any added line is refused.

### The owner's protected publish gate (install once)

The pre-push gate never runs the scanner or policy of the checked-out branch: a branch could replace them. The
owner installs a reviewed copy once, from a checkout they have reviewed:

```sh
python3 -I scripts/install-publish-hook.py --set-hooks-path
```

This copies `scripts/check_identifiers.py`, `scripts/publish-policy.json` and `scripts/publish_gate_hook.py`
into `~/.config/codex-claude-agent-orchestration/publish-gate/<digest>/` (owner-only, read-only, named by the
SHA-256 of their manifest) and writes owner-only hooks in `~/.config/codex-claude-agent-orchestration/publish-gate/hooks/`.
`--set-hooks-path` points this repository's `core.hooksPath` there, so no branch can replace the pre-push hook;
its `pre-commit` runs the same protected copy with `--staged --identity` (never the working-tree scanner). On every push the gate checks the copy against
its digest and refuses if it is missing or changed, and it always requires your private term list
(`~/.config/codex-claude-agent-orchestration/identifier-denylist.txt` or `$AO_IDENTIFIER_DENYLIST`): no list, or
an empty one, refuses the push. Without `--set-hooks-path`, `git config core.hooksPath .githooks` uses the tracked
`.githooks/pre-push` and `.githooks/pre-commit`, thin forwarders that refuse when the protected gate is not installed. Re-run the install
after a reviewed change to the scanner or policy.

Before merging any pull request on GitHub (fork pull requests included), scan it with your private terms:

```sh
git fetch origin pull/N/head:refs/publish-gate/pr-N
~/.config/codex-claude-agent-orchestration/publish-gate/hooks/scan-range origin/main..refs/publish-gate/pr-N
```

**What this gate is, and is not.** It protects against ACCIDENTAL publication: a mistaken commit or push from a
checkout that has the gate installed. It is a local, client-side check, so a deliberate publisher can skip it:
`git commit` or `git push` with `--no-verify`, overriding `core.hooksPath`, other checkouts without the hooks, or
commits made on GitHub itself (GitHub web edits, merge dialogs, tags made in the UI). It is not a guarantee
against someone who means to publish. It defends against accidental publication only (decision 1040). CoCoLo's
agent-side guard (S53g) is not active in 0.8.86, so nothing in CoCoLo stops an agent working in this repository from
skipping the gate; the temporary project guard (a blocking hook the owner installs in a project, outside CoCoLo) remains
the agent-side measure. See docs/security-model.md.

The raw-evidence path rules (`*.log`, `*.run.json`, `evidence/` folders) and the test-run transcript line rules
apply to every path in the repository, not only `docs/`; `transcript_allowlist` in `scripts/publish-policy.json`
names the tests that intentionally contain such text. When the remote advertises a tip this clone lacks, the
pre-push gate fetches it before excluding it, and refuses the push if it cannot.

### What CI checks, and what it does not

CI holds no secret. Its `publish-hygiene` job scans the full PR base/head or push before/after range with
complete history, with the general patterns only (home and temp paths, hostnames, non-noreply emails, raw
evidence); the job output says so. The owner's private terms are checked only by the protected local gate
above. The job never runs candidate code: the scanner and policy come from the default branch (for a push to
the default branch, its previous tip; for a tag, the default branch), and candidate commits are fetched as git
objects only. A pull request's workflow file comes from the candidate itself, so this check is a backstop that
does not authorize publication. A CI scan runs after the push, so it cannot undo disclosure of what was pushed.
OWNER step: make `publish-hygiene` required in the branch ruleset after review; the ruleset that requires it
blocks merges to main while it fails. This change does not alter rulesets.

Keep raw evidence outside the repo (`~/.local/state/cocolo-evidence` locally, `$RUNNER_TEMP` in CI).
Commit only short scrubbed summaries. `scripts/publish-policy.json` blocks new raw docs timings,
requirement logs and red/green/run transcripts. Its known exceptions inventory existing files for
follow-up cleanup; it never authorizes re-adding them. See the [builder guidance](docs/requirements/publish-gate/BUILDER.md).

## Documentation

User and contributor documentation lives in [docs/](docs/README.md). The
[security model](docs/security-model.md) and SECURITY.md's known limits must agree; update both when a
limit changes.

## Planning material

Plans, design working documents and research live on the `planning` branch, not on `main` or the version
branches. Check it out beside your clone:

```sh
git fetch origin planning
git worktree add ../planning planning
```

That branch has no scripts of its own; run the identifier scan there from your code checkout:
`(cd ../planning && python3 "$OLDPWD/scripts/check_identifiers.py")`.

## License

Contributions are accepted under the [Apache License 2.0](LICENSE) (section 5), the project's license.
