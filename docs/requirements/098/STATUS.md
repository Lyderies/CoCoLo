# Direct state-read compatibility

The 0.8.97 correction passed all 26 initial measures but replaced the original direct load exception. Preserve that exception while retaining the startup hold, plain retry and non-writing shutdown behavior. Keep the rejected version's record and extend the version tests first. No activation or changes to original behavioral checks.

All 52 focused checks passed on the working correction after five version failures and the original direct-read error. The lookup now re-raises to direct callers. The runner boundary reports a fixed refusal only after the lookup failed. Lock cleanup still runs. No new sessions, launches or gate changes. The inventory changed only the runner module hash from 0.8.97. Lint passed. Wider native checks, independent source decision, affected coverage, live verification and publication remain open.
