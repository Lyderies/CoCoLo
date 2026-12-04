# 0886-small: no home path in stored review outputs; scanner diff-marker false positive

Branch fix/0886-small, base 7ef0adf5 (installed 0.8.85). Owner decision 1028 (code-writing builder).

| ID | Requirement (observable) | Tests |
|---|---|---|
| R0886-P1-HOST | The host shows the account's home folder as `~` in a dispatched child's result and bridge report BEFORE the result is validated, digested, recorded or handed to a verifier (`bridge.prepare_dispatch_result`, the one step both the bridge and the project service's worker take). Every spelling of the home folder is covered (account database and HOME, as written and resolved, the macOS `/System/Volumes/Data` form, a `file://` URL); a longer name that merely starts with the home path (home `/Users/user`, text `/Users/username`) and a path that only contains it (`/opt` followed by the home) are left alone. Result validation is unchanged and runs on the redacted result. | codex:tests.test_result_diagnostics HomeRedactionTests |
| R0886-P1-RUNNER | `learning-review` (review_runner) never writes an absolute home path into its work folder: every saved CLI reply (dispatch.json, vdispatch.json, result.json, vresult.json, the step replies) shows the home folder as `~`, and the stage markers and their bindings still verify (finish still accepts an honest review). | codex:tests.test_review_runner HomeRedactionRunnerTests |
| R0886-S2 | scripts/check_identifiers.py's email rule needs at least one letter or digit in the local part: a unified-diff added/removed decorator line (`+@dataclasses.dataclass`, `-@contextlib.contextmanager`) is not an email; real addresses (also with `+`, `.` or `-` around letters, and after a diff marker) are still found, and every existing email test still holds. | root:tests.test_check_identifiers EmailDiffMarkerTests |

## Why redact before digesting (P-1 decision)
The dispatched result is bound by keyed digests in several places: the ledger's dispatch record, the host outcome digest made
by `learning-record-host-result` from result.json, the stage bindings in review_runner, the verifier's input, and QA's
comparison of the saved bodies with the host's originals. Redacting only "fields not covered by a digest" is impossible for
the result (every field is covered), and redacting result.json after the fact would make it differ from the ledger's copy.
So the host redacts once, at the single step before any digest (prepare_dispatch_result), and everything downstream carries
the same redacted bytes. review_runner applies the same function to every reply it saves; for a same-build host it is a
no-op on the result, and if a spelling were ever missed by the host the record step refuses the mismatch (fails closed: the
path never sits in a passing review). Redaction only shortens strings and replaces path text; it changes no key, type,
verdict or axis, and validation still runs after it.

Not in scope (follow-up): the macOS per-user temp form (`/var/folders/...`, also flagged by the scanner) of the
host-private dispatch workspace is not rewritten here.
