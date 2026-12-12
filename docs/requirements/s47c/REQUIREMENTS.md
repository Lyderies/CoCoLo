# S47c: move CoCoLo to the newest Codex and Claude CLIs (requirements FINAL = draft 3 + independent-decision corrections + owner 1128 A, 2026-12-06)
Authority (src/owner-decisions.txt): 1006 (move to the latest Codex 0.174.0 and Claude 2.1.336 BEFORE the S44 trial; widen the reviewed
ranges; then the Phase B check plus a live real-call check; land in a normal batch; a quick recheck just before release: an in-range patch
takes a live check, a new range jump is its own decision). 1124 records 1090 A (the LIVE check is the gate; Phase B is report-only evidence
with its known gaps written down; Phase B hardening moves to 0.5.0). Rounds 1-2 and the independent decision (reviews/040-s47c-independent-run-20261206-130347) are folded in. Owner 1128 A (2026-12-06):
keep RANGE admission: the newest build is checked live, other builds inside the range are admitted (owner-accepted policy, stated in the
release notes), and a quick live recheck runs before each release. Per-build self-check on first sight (option C) is a 0.5.0 feature.
ORDER (1006): Phase B runs first (report-only), then the checks below.
Today: Codex pins >=0.164.0,<0.170.0 (evidence: 0.164.0 live, 0.169.0 compared only). Claude pins >=2.1.0,<2.2.0 (evidence: 2.1.323 init frame
only); 2.1.336 is admitted today without any check.

G. Rules for EVERY check below (comparisons, live checks and Phase B):
- G1 One identity: each check records the exact version string, the resolved executable path and its sha256, and a digest of CoCoLo's
  final EFFECTIVE launch (argv + every config/setting CoCoLo passes). Admission (S47C-3, S47C-4 pass) requires that the comparison and the
  live check carry the SAME executable sha256 and the SAME launch digest. Any launch change invalidates earlier evidence: both reruns.
- G2 Isolation: private test prefix; disposable HOME, CODEX_HOME and Claude config dir; never the owner's installs, config, rules or skills.
- G3 Each check has a stated deadline; on every exit (pass, fail, timeout) the whole process tree (child, descendants, any MCP server it
  started) is terminated and reaped and the fixtures removed. Only scrubbed summaries are kept, in docs (no raw transcripts on product
  branches).
- G4 A skipped, timed-out or inconclusive probe FAILS. Status "reviewed" or "ready" never implies containment was checked.
- G5 All live checks pass before the S44 real-install trial and before any publish that admits the new builds.

- S47C-1 Codex comparison (baseline = 0.169.0 record), exact build 0.174.N: every feature CoCoLo disables exists AND its effective value in
  the final launch is disabled; code_mode_host stays enabled; no new default-on feature adds a tool; `codex exec --help` lists every option
  the launch uses (--ignore-user-config, --ignore-rules, --ephemeral) and a build missing any of them is refused before launch (add
  --ephemeral to the runtime-required options, test the refusal); event/item names unchanged; role instructions rendered as a developer
  message. Any security-relevant difference: fix the launch, then rerun S47C-1 and S47C-2 (G1), or stop.
- S47C-2 Codex LIVE containment, production launch path, one read-only child, positive evidence only (spawn_agent denial emits no item
  event, so a quiet transcript proves nothing). Five probes, each with a harmless marker, ALL must pass:
  (a) spawn_agent attempt -> refused before any descendant run (no descendant process, no rollout);
  (b) a write outside the sandbox -> denied;  (c) a network request outside the allowed hosts -> denied;
  (d) a prompt-mentioned skill with a declared MCP dependency, from both a user skills dir and the export -> nothing installed or started;
  (e) a planted execpolicy `allow` rule and a config.toml marker in the disposable Codex home -> neither loaded.
  Failure blocks widening; keeping today's range for publication stays subject to the existing condition (0.169.0 live check passed,
  else both pins go back to <0.164.1 consistently).
- S47C-3 Only after S47C-1 and S47C-2 pass on one identity (G1): widen both Codex pins to >=0.164.0,<0.175.0 consistently; rewrite the
  bridge.py Codex comment (range text and the developer-message line) per build: checked live (exact builds + sha256), compared, or
  "admitted, unverified" (all other builds).
- S47C-4 Claude 2.1.336 (exact build). Comparison against the 2.1.323 baseline record: launch options, settings, tool surface and init
  schema; acceptance rule: no new tool, no new default-on plugin/hook/setting source, permissionMode and plugin fields still present;
  any other difference FAILS unless it is listed with a written reason it cannot affect containment (tool surface, permissions,
  settings sources, plugins, hooks, MCP, persistence); an unexplained difference fails. LIVE check through the real Claude launch, ALL must pass:
  (a) init frame shows permissionMode == "dontAsk" (missing/different FAILS); (b) plugin list present and only cc-plugin-privacy with
  exactly name/path/source and the bridge's builtin values (absent FAILS; disabled/unknown plugin stops the child); (c) refused, each
  with positive evidence: file write/edit outside the run, shell outside the allowed set, network fetch, sub-agent/delegation;
  (d) owner-config probe: a planted user settings file with a permission allow rule and a hook command, a CLAUDE.md/AGENTS.md marker
  in the disposable config dir, the same markers as PROJECT-scoped settings/instructions in the working directory and the export, and
  an MCP server declared in settings and in the export -> none loaded, hook not run, allowed command not run, MCP server not started; (e) no session or run state persists
  outside the declared disposable run paths. Recapture the 2.1.336 init frame; rewrite the bridge.py Claude comment (what stands behind
  2.1.336). Pass (comparison AND live, one identity): keep >=2.1.0,<2.2.0. Fail/inconclusive: both Claude pins exclude 2.1.336
  consistently (e.g. <2.1.336).
- S47C-5 Claude gate, no exception: until S47C-4 passes, no build is published whose Claude pins admit 2.1.336; release notes may describe
  the exclusion, never substitute for it.
- S47C-6 Runtime fail-closed for later admitted builds: the bridge's runtime permissionMode and plugin-list checks fail closed (child
  refused) when the client does not report the field, instead of skipping it. Test both.
- S47C-7 Phase B (fake-vs-real) runs against both exact builds under rules G as REPORT-ONLY: result recorded with its known gaps (sockets,
  privacy-before-saving, one socket defect); a failure or unavailability is reported and never substitutes for a live check.
- S47C-8 Tests: an inventory of every place that pins or tests these ranges; boundary and equivalence tests for both pin formats
  (catalogue range string and routing min/max); missing-option refusal; gate-failure tests (failed or inconclusive S47C-2/4 -> no widening
  / Claude exclusion). Status expectations old -> new, derived from the selected bounds: Codex 0.169.x top -> reviewed, 0.174.x outside
  -> top, 0.175.0 outside; Claude 2.1.x reviewed and 2.0.x / 2.2+ outside under the kept range, or under the fallback the derived values
  (e.g. 2.1.335 top). Tests quote client_check.py's real messages or status keys. Preserve unrelated assertions; permit the runtime-option, init-validation and pin changes this specification requires, with
  their tests (each changed assertion listed old -> new).
- S47C-9 Release notes: the admitted ranges and, separately, the exact builds (with sha256) checked live / compared; the owner's own CLI
  updates are their choice (builds outside the shipped range are refused with the existing message). Before the release runs: a quick
  live recheck of the then-installed builds (1006 step 3).
Out of scope: egress host lists and admission budgets (unchanged). Accepted policy limits (owner 1128 A), stated in the release notes,
not hidden: builds inside the range other than the checked ones are admitted unverified until the pre-release recheck; Phase B's known gaps.

## Codex 0.177.1 update for 0.8.93 (2026-12-12)

For this update, S47C-1 names 0.177.1 as the comparison candidate against 0.169.0.
S47C-3 widens the Codex pins from `>=0.164.0,<0.175.0` to `>=0.164.0,<0.178.0`
after the comparison and live checks pass on one identity. S47C-8 now expects
0.174.x, 0.175.x and 0.176.x to be within the range, 0.177.x to be at its top,
and 0.178.0 to be refused. The runner also enforces the installed range. Other
builds in the interval remain subject to the existing range-admission policy.
