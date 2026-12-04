# Existing assertions

None changed or removed. All imported Go test assertions and the Python exact
source-manifest equality assertion remain unchanged. Fix round 1 edits only
working-note citations in Go comments and adds a Python publishing-safety test
in the existing registered module. That test failed before removal because docs
contained 310 working notes beyond the 16 required fixtures.

The retained engine fixture has 22 identifier-only substitutions. Its original
and imported hashes, and original hashes for four comment-only citation edits,
are recorded in packages/terminal/source-origin.json. The manifest now hashes
the retained bytes and lists all 311 dropped paths with their reason.
