# S53g redesign input (round 3), after the independent refusal (decision 1037) and D1067

S53g is switched off in 0.8.86 (D1067; docs/requirements/b0886r2/). Its code and tests stay, dormant. These are the
findings of the confirm review (reviews/040-batch0886-r1-confirm-run-20261205-104742, worker and verifier, control
project) that the redesign must answer first. Each names what the round-2 guard did and the smallest correction the
reviewers proposed; the redesign may choose a different structure (for example deciding on effects, not syntax).

## HIGH (blocking; the reason S53g was refused)
- G1 find action order. `-delete` was treated as an ignorable flag and name/path tests were collected wherever they
  stand, so `find . -delete -name '*.pyc'` was classed like the safe reversed order although find deletes before it
  tests the name (it can remove .claude settings, git hooks and configuration). Correction: model find's evaluation
  order, or refuse any narrowing test after a destructive action; real-hook refusal test beside the safe-order control.
- G2 git rm/mv of configured hooks. Every non-cached `git rm`/`git mv` target skipped every gate root, not only git's
  own administrative folder, so with `core.hooksPath=.githooks` `git rm .githooks/pre-push` removed the active
  publication hook. Correction: exempt only `.git` internals; keep configured hooks folders and include sources
  protected; tracked custom-hooks regression. Also unmodelled: `git checkout <rev>`, `reset --hard`, `clean -fdx`,
  `stash -u` rewriting a tracked or untracked in-repository hooks folder.
- G6 Codex project hooks. Verify promoted a matching `.codex/hooks.json` to project-level protection, but the
  protected-settings inventory, protected roots and exact-file fallback covered Claude settings only, so a file-tool
  write could empty `.codex/hooks.json`. Correction: protect every recognised hook/configuration file and its
  ancestors through the same target machinery; write, patch, move and ancestor-deletion tests.
- Case-insensitive paths (verifier). Every comparison was case-sensitive (`_inside`, `_claude_settings`, the .claude
  base check, the owner-tool substring test; `_resolve_path` kept the case as written), but macOS's default APFS is
  case-insensitive, so `.CLAUDE/settings.local.json`, `.GIT/hooks/pre-push`, `~/.GITCONFIG` or `ENFORCE/` passed every
  protected-path check. Correction: compare existing ancestors by (st_dev, st_ino), or casefold on case-insensitive
  volumes; Write and shell regressions.

## MEDIUM (verifier rating; worker rated G3-G5 HIGH)
- G3 git configuration parser. Values ended only at LF and internal tabs became spaces, so a CRLF `hooksPath`
  became `gate/hooks\r` (protection named the wrong folder) and a CRLF alias `p = push --no-verify` hid `--no-verify`.
  Correction: Git's whitespace semantics (CRLF, tabs per git version); parser-equivalence tests against
  `git config --file -`, real-hook deletion tests.
- G4 `..` before symlinks. Configuration sources and hooksPath were normalised lexically before realpath, so
  `hooksPath=link/../gate` protected the wrong folder. Correction: resolve raw components with the component-wise
  resolver before normalising; include and hooksPath symlink-parent tests.
- G5 includeIf. Conditional includes were read without evaluating their conditions and later reads overwrote aliases,
  so an inactive include could hide an active dangerous alias. Correction: Git-equivalent condition and precedence
  handling, or refuse an alias whose effective definition is uncertain; non-matching-include test.
- N2 installer fallback. A read or merge failure of an existing managed policy silently rendered an enforcement-only
  fragment, dropping the administrator's other hooks and permissions. Correction: refuse with an actionable error;
  unreadable and invalid-shape tests.
- N4 managed-policy health. A missing, empty or unreadable policy was skipped and enablement (`disableAllHooks`) was
  not checked, so health could be clean after enforcement disappeared. Correction: keep the expected managed
  inventory and validate effective enablement for both hosts; deletion and disablement tests.

## LOW
- N3 legacy log.seq. `read_seq` returned {} for the round-1 two-field format and setup repaired only None or rebuilt
  records, so health kept reporting an invalid record until the next guard append rebuilt it (temporary false alarm;
  no published release wrote that format). Correction: migrate/rebuild under the lock in setup; old-format tests.

## Also recorded by the reviewers (limits, not counted as defects)
- Any unparseable or unreadable git configuration source refused every writing call, including system files git
  itself ignores (all five SYSTEM_CONFIGS were read; git reads one): a lock-out risk.
- Normal-work limits: `write_stdin` restricted to answers and control keys; committed .claude/settings.json edits
  refused; find -delete refused past 512 protected-tree entries; effects inside allowed programs and tool-capability
  coverage unverified; Codex strict requirements and child hooks unprobed live (#10).
