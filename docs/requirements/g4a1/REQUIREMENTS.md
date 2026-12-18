# G4 A1: contained custody cleanup windows

Authority: builder brief; reviews/040-n094b-confirm1/STATUS.md AB9, AB12,
AB13 and H-N094B-LATER; docs/requirements/n094/STATUS.md activation blockers.
Runner and containers stay OFF. All evidence uses fake activation and temporary
files; container_launch.py, proxies, real credentials and engines are excluded.

- G4A1-AB13: A nested replacement between identity sampling and source reopen
  refuses deletion. Persist its rejected identity and detachment binding before
  empty-staging cleanup. Repeated production cleanup retries preserve its inode
  and contents, including when evidence is saturated or persistence fails.
- G4A1-AB9: Every remaining custody unlink/rmdir uses a pinned verified parent
  and an immediate no-follow identity recheck, or has explicit unreachable-window
  proof. Children must have stopped before cleanup; fd-relative operations cannot
  protect a namespace against a concurrent writer after the final syscall check.
- G4A1-AB12: Interrupted staging is either reclaimed by proven identity or
  explicitly retained with durable custody, preserving unowned replacements.
  Cleanup must surface the first error even if staging housekeeping also fails.
  Rejection evidence saturation must refuse further deletion and be reported.
- G4A1-LATER: Disposition retry diagnostics, terminal removed retention,
  non-ENOENT marker lookup failures, marker-only crash leaks, and the scope of
  rejection-list protection in STATUS.md. Changed behavior needs a red test.

Merge bar: failing tests before implementation; named contained/n094, mounts,
workspace, lifetime and activation wrapper runs; metadata validation and identical
double catalogue generation; pinned Ruff and whitespace checks. Sandbox failures
and primary native replay obligations are reported explicitly. No commits here.
