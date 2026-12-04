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

## Security review 040-0885fast fixes (H1, H2, H3, M1)

Red first: `PublishGateReviewTests`, 5 tests, 0.803 s, 7 failing assertions/subtests (H1 checkout ref was
the candidate head; H2 missing secret did not fail, no fork notice; H3 messages, identities, tags and ref
names unscanned; M1 raw lines in legacy files accepted). Green: `test_publish_gate` 21 tests 6.2 s;
`test_ci_stages` 13, `test_check_identifiers` 19, `test_identifiers_parity` 33 (1 skip),
`test_generate_test_metadata` 8 (7.7 s), `test_test_framework` 45, `test_s33d_terminal_release` 17,
codex `test_s14g_hold_queries` + `test_lifetime_cap_guard` 18 tests: all passed. Metadata errors: none.
Catalogue twice byte-identical; ruff, `sh -n`, YAML parse, `git diff --check`, tree identifier scan passed.

- PG-6 (H1): CI checks out the default branch (push: main before the push) with no persisted credentials,
  fetches the candidate as objects (`refs/pull/N/head`), runs the trusted scanner and policy; trap deletes
  the term file. Test runs the real step shell against a hostile candidate scanner and narrowed policy.
- PG-7 (H2): same-repo missing/blank secret exits 2 with a plain message; forks print
  "general patterns only"; `--require-denylist` refuses an empty term list.
- PG-8 (H3): commit/tag objects scanned (identities via check_person, headers, messages; signature
  bodies skipped); `--ref` scans pushed ref names; hook passes remote refs; CONTRIBUTING documents the
  pre-push hook as the pre-publication gate and the ruleset blocking merges to main.
- PG-9 (M1): `forbidden_added_lines` in the policy applies to added lines of legacy raw-evidence files.

Residual for owner/primary: (1) bootstrap: until main carries this scanner, `publish-hygiene` fails on
the PR that introduces it (main's scanner lacks `--range`); admin bypass needed once. (2) A same-repo
`pull_request` run uses the candidate's workflow file; only collaborators with write access can do that,
and fork PRs get no secrets. `pull_request_target` was not used (it is the riskier pattern).
(3) The owner must add the `AO_IDENTIFIER_DENYLIST` secret before the job can pass in this repository.
