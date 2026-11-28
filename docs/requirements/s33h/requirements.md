# S33h accepted requirements — TERM-20

Authority: PLAN-0.4.0-v2.md S33h; PLAN-0.4.0-terminal.md §2/TERM-20;
DESIGN-0.4.0-goal-loop.md §2 (goal budgets are ceiling and reserve %);
owner decisions 616, 341, 568 and 621. Work is read-only; limit writers remain TERM-19 / 0.5.0.

- S33H-READ: `settings.get` is a read-scoped projection of `goal/goal.json`:
  `settings.owner_ask`, `settings.limits.goal_ceiling`, `settings.limits.reserve_pct`.
  Preserve a known empty ask-list; never substitute defaults for missing/unreadable values.
  Every-method × every-scope fixtures include the new read without changing assertions.
- S33H-BOUND: use bounded, no-follow record reads, pinned goal directory, and the existing
  absolute method deadline. Return plain `unknown` for missing, damaged, oversized, unsafe
  or invalid fields. Accept at most 20 kind identifiers of at most 80 characters;
  never pass through goal text, routing/model fields, secrets, money or private paths.
  A successful settings read writes no records, sends no context and starts no tool.
- S33H-UI: F5 Owner-ask rules and Budgets show the captured core values in plain words,
  read-only, through the API. Unknown stays unknown. Health-limit settings are
  `not available yet`: S35's configurable source is absent on this base. No writer,
  VERSION bump, digest update, sockets, provider CLI or .git writes.

Wire names use `limits` for nonmonetary budgets, preserving the existing global money filter.
