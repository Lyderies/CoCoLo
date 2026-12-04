# S37g R8b requirements

Authority: accepted DESIGN-0.4.0-R8b-close-after-update.md, decisions 638, 640 and 643, in the primary worktree. Decision 643 retains existing stricter refusals; no stored records, decoder exceptions or reason codes are added.

## S37-R8b-1

Close active or paused same-session orchestrations after one or more verified runtime updates.

## S37-R8b-2

Judge all unfinished work under the sealed original scope inside the close transaction.

## S37-R8b-3

Require verified store-local takeover provenance and sealed checkpoints, with commit-time revocation.

## S37-R8b-4

Retry predecessor scopes only for close after other_scope, in hint order with fresh enrollment and at most 16 candidates.

## S37-R8b-5

Preserve exact close replay through further updates and refuse changed payloads, terminal mutations and broken or overlong lineage.

## S37-R8b-6

Enforce adopted operations close/status/rollover in both service authorizers, refusing other mutations including replays.

## S37-R8b-7

Keep strict decoder scope matching for original-scope close and status replies.

## S37-R8b-8

Publish and validate bounded verified predecessor hints, keeping ambiguous successors and excluding cycles.

## S37-R8b-8a

Fix round 2 (review HIGH-1, `reviews/040-s37g-build/RESULT-review.md`): a real host computes the earlier-runtime chain on its store's writer thread, also when its owner thread publishes the hint (one bounded queued writer read, `history_writer_busy` after 5 s, never a store read off the writer); a real CLI closes an orchestration opened before a real update. Shown natively with no substituted lane, `_stored`, store or transport (`tests.test_s37g_native_close_after_update`) and socket-free on a real runtime and writer thread.

## S37-R8b-9

Print plain close-after-update success and fixed state/other-scope guidance.

## S37-R8b-10

Portable backups never import takeover authority or sealed lifecycle rows; retained history needs local takeover and remains subject to B6.

## S37-R8b-11

Real pre-B4t archived updates never acquire missing takeover authority.

## S37-R8b-12

Refuse forged hints, foreign handles/projects and unenrolled or non-host identities.

## S37-R8b-13

Serialize admission and close on the existing writer transaction with no interleaving write or subsequent dispatch grant.

## S37-R8b-14

Keep event/usage/open-count limits and bound unsuccessful candidate exchanges.

## S37-R8b-15

Preserve metadata-only status, old-scope rollover successors and host-class isolation.
