# S47c builder brief
Build exactly docs/requirements/s47c/REQUIREMENTS.md (final; reviewed in reviews/040-s47c-requirements*, decided by the independent review
and owner 1128 A). Branch feat/s47c-clients from batch/0887 10e556ca. Do NOT change the version (the primary sets it at merge).
Order: Phase B report-only run first (the Phase B tool lives on branch feat/phase-b / ~/Code/temp/cocolo-phase-b: read it, do not edit that
worktree; if it cannot run here, record "unavailable" per S47C-7), then S47C-1/2 (Codex), S47C-4 (Claude), then pins and comments (S47C-3/
S47C-8), runtime fail-closed (S47C-6) and tests, release-notes text (S47C-9).
Real CLIs: install the exact builds into a PRIVATE prefix under this worktree's ignored tmp area (e.g. npm --prefix), with disposable
HOME/CODEX_HOME/Claude config dirs (G2). Never touch the owner's ~/.codex, ~/.claude, ~/.local/bin/codex, /opt/homebrew/bin/claude, their
config, rules or skills. Live checks make real model calls through the owner's existing provider sign-in only if the production launch
path needs it; if a sign-in is required in the disposable home and none can be used safely, STOP and report (do not copy credentials).
A failed live probe is a RESULT: record it, do not widen, report. Scrubbed summaries only in docs (no raw transcripts).
BUILDER-RULES-0.4.0.md apply (red first, no assertion weakened, register tests, ruff, commit). Report under 10 lines.
