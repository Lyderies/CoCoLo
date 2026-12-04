# S33h — TERM-20 F5 core settings read

Authority: PLAN-0.4.0-v2.md S33h; terminal plan §2/TERM-20; decisions 616/341.
Read `settings.get` through the existing API snapshot. Show the goal ask-list kinds,
launch ceiling and usage reserve threshold read-only in F5 Owner-ask rules / Budgets.
Unknown values remain unknown; an empty ask-list means no kinds listed. S35 health
settings are not on this base: show `not available yet`. No limit writers.
Re-capture the contract against cocolo-s33h-pkg using an in-process, socket/process-guarded
capture. Keep old assertions intact; document fixture extensions old -> new.

Micro round 2 (decision 644): use the writer's SAFE_NAME grammar (40 characters,
40 kinds) and SECRET_KEY/SECRET_VALUE checks, with no provider deny-list. Drop
individual invalid kinds with a visible count; keep the rest readable. Show the
engine's fixed 80% reserve and say it is fixed in this version. Say "The goal may
ask..." only for a running goal; name other known states. Keep the health-limit
line unchanged until the S35 batch merge. Preserve existing assertions even where
they require superseded behavior, and record those failures separately.

Micro round 3 (decision 646): replace only the rejected round-1 expectations
with decision 644 values, including the Go 75% -> 80% expectation, and document
all old -> new values in assertions.md. Every other assertion remains; this
supersedes the round-2 preservation instruction for the authorized expectations.
