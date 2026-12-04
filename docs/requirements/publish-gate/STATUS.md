# Publish gate status

PG-1..PG-5 implemented and red-to-green locally. Final focused run after all changes:
37 tests in 10.971 s (`test_publish_gate`, `test_ci_stages`, `test_generate_test_metadata`), all passed.
No repository commit, push, install or ruleset change was made. Existing assertions are intact.

Requirements recorded first. Red run: 25 tests, 1.317 s, 17 failing assertions/subtests.
PG-1: range option missing; PG-2: CI job missing; PG-3: hook missing;
PG-4: policy/guidance missing; PG-5: pre-push documentation missing.
Additional red evidence: literal Git pathspec bypass (1 test, 0.150 s), transcript extensions
(1 test, 0.246 s), final pre-push record without newline (1 test, 0.073 s).
All were reproduced before their fixes. The oversized/binary regression also exposed and fixed
quadratic email candidate matching; no existing assertion was changed.

Green evidence before the last hook hardening: 150 tests, 14.274 s, one existing skip, across
`test_publish_gate`, `test_ci_stages`, `test_check_identifiers`, `test_identifiers_parity`,
`test_generate_test_metadata`, `test_test_framework`, `test_s33d_terminal_release`.
Named parallel-runner checks, invoked through the checked native wrapper, also ran
`root:test_publish_gate`, `root:test_ci_stages`, `codex:tests.test_s14g_hold_queries`,
`codex:tests.test_lifetime_cap_guard`: final run 47 tests, no metadata errors (19.031 s including
preflight/adapter overhead; runner execution 5.5 s). This run covers the final hook hardening.
The temporary native-wrapper adapter was removed after use; it left no registered test module.
Catalogue generated twice with the prepared interpreter, byte-identical. Final catalogue SHA-256 is
`f4202bb384a272f3298f59fd5b827bf8725f87c5bb80e80092880e6071baf8c5`.
Raw transcripts stay outside the repo; they are not committed evidence. No full or unfiltered affected run was made:
the task authorizes only named modules through the checked native wrapper.
Ruff, shell syntax, `git diff --check` and the tree identifier scan passed (six private terms loaded).

Follow-up: the policy enumerates 672 existing raw evidence paths for owner cleanup, without deleting
them. New refs conservatively scan all reachable history, including legacy additions; the inventory
does not waive those findings. The owner must resolve any such history finding before publication.
CI uses the scanner's existing denylist loading convention; GitHub runners need owner provisioning
of private terms if those terms are to be checked there (the native private denylist remains outside Git).
Code-writing builder exception; no commits permitted by the task. Independent security and
other-provider reviews remain acceptance steps for the primary, through installed CoCoLo.
Owner steps: enable both hooks in publishing checkouts, make `publish-hygiene` required after review,
schedule legacy cleanup and authorize publication from the cleaned public history.
