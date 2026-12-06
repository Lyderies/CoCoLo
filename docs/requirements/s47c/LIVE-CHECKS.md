# S47c live checks (owner 1131 yes / D1134: the owner signed in once in throwaway folders)
Sign-ins (owner-provided, owner-only 0700/0600, git-ignored):
- Codex: CODEX_HOME=build/s47c/live-homes/codex (auth.json, file store). Use it as the Codex home for the Codex live checks.
- Claude: build/s47c/live-homes/claude/oauth-token (a long-lived token from `claude setup-token`). Pass it ONLY as the environment
  variable CLAUDE_CODE_OAUTH_TOKEN to the Claude processes under test, read from that file at run time, with CLAUDE_CONFIG_DIR pointing
  at a disposable dir.
CREDENTIAL RULES (absolute): never print, log, echo, copy, commit or put into any summary, test fixture, error message or transcript the
contents of auth.json or oauth-token; never copy them elsewhere; never touch the owner's real ~/.codex, ~/.claude or keychain. Scrub any
captured output of tokens before keeping even a summary. The probe markers (execpolicy rule, config.toml marker, skills, settings, hooks,
CLAUDE.md/AGENTS.md, MCP declarations) are planted in per-check disposable copies of NON-credential files or in the throwaway homes and
removed afterwards; auth files are never modified.
Run, per REQUIREMENTS.md (G1-G5, S47C-2, S47C-4) and the decided policy (owner 1128 A):
1. Codex 0.169.0 live containment (S47C-2 probes a-e): this is the publication condition for keeping today's range.
2. Codex 0.174.0 live containment: only if it passes on the SAME identity as its passed comparison, widen the Codex pins per S47C-3.
3. Claude: the newest build inside the narrowed range that is installable (check 2.1.335 exists; else the newest below 2.1.336) gets the
   S47C-4 comparison against 2.1.323 and the live probes a-e; record the result; the pins stay <2.1.336 either way.
Each check: exact build sha256 + resolved path + launch digest recorded in the gate record; deadline; full process-tree cleanup; only
scrubbed summaries kept. A failed or inconclusive probe is a RESULT (no widening), never worked around. Real model calls: keep them few
and short (one small prompt per probe).
Update EVIDENCE.md, STATUS.md, the gate record, bridge.py comments and CHANGELOG exactly per the results; tests for any pin change.
BUILDER-RULES apply; no version bump; commit; report <10 lines.
