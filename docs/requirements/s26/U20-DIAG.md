# U20 stage E: fixture-provenance diagnosis (2026-12-12, COCOLO-EXCEPTION builder, claude-opus-5-5)

Outcome: **FIXTURE-CORRECTED (partial).** The positive baselines' `refused=true reason=predecessor_unverified` was a fixture
provenance inconsistency, not a production defect. After a single shared-fixture correction the drained and populated positives
(handoff and window call sites) and all but one exact negative refusal pass. Two other failures remain. One is an unsupported
argument in a Stage E test. The other is a production crash, recorded here for a separate reviewed step. No production code was changed.

## 1. Exact refusing predicate and observed values

Path: `cli.py:_takeover_check_report` (~716-733) -> `takeover_preflight.read_plan` -> collector identity block
(`takeover_preflight.py:240-246`):

```
except CollectorError:                     # no collector is listening in the fixture
    if authorization is not None:
        collector = dict(version=authorization['runtime_version'], digest=authorization['runtime_digest'])
        if not _accepted(collector, releases):
            raise TakeoverError('predecessor_unverified')   # line 246
```

`_accepted(identity) = identity == {PACKAGE_VERSION, COLLECTOR_RUNTIME_DIGEST} or verified_predecessor(identity)`
(`takeover_preflight.py:27-29`). `verified_predecessor` needs a strictly lower version that the release catalogue lists.

These values were observed by a temporary test-side diagnostic that ran in the protected copy's interpreter and in the project
tree's interpreter. The diagnostic was then removed and never committed:

| value | observed |
|---|---|
| PACKAGE_VERSION (both interpreters) | 0.8.88 |
| COLLECTOR_RUNTIME_DIGEST (computed from files at import, `collector_client.py:65`) | `afedd9a2…e147f6` (fixture runtime: host_paths.py rewritten) |
| state `collector-authorization` | version 0.8.88, digest `108fc81b…8ffe` (unmodified checkout runtime) |
| release catalogue (`release_versions`) | 0 entries (checkout has no shipped catalogue in this layout) |
| `trusted_package(project)` | accepted (equals the current identity) |

The comparison is `{0.8.88, 108fc8…} != {0.8.88, afedd9…}`. The authorization's version is not lower than the current version,
and the catalogue is empty, so the predecessor check is false and the predicate refuses. This is correct production behaviour.
The production authorizer `learning_store.authorize_collector_runtime` (~2249-2254) also refuses one version with two
digests (`runtime_conflict`).

## 2. Why the fixture was inconsistent, and the correction

The ledger fixture (`test_learning_store.LearningStoreTests.setUp:112`) authorizes the unmodified checkout runtime. The shared
`protected_runner_check` fixture then rewrites `codex_agents/host_paths.py`, which is listed in `RUNTIME_FILES`, and installs
that copy. So the disposable account was authorized for runtime A and ran runtime B under the same version. No release can
produce that pair.

The correction is made once, in the shared fixture only (`tests/test_runner_check_authority.py`, `protected_runner_check`, after
`install.protected`). The fixture runs the **production authorizer from the protected copy's own interpreter**. That interpreter
computes its own digest. The fixture removes the checkout runtime's authorization, calls
`authorize_collector_runtime(state, <copy>/cli.py)`, and asserts that the authorized digest equals the fixture's recomputed
runtime digest. No production check is weakened. No per-case patch is added. The takeover predicate is unchanged.

Also added: `test_real_protected_entry_reads_other_version_host_hint` now asserts `report['refused'] is False`.
(The refuse-mode baseline already asserted `refused is False`.)

These test edits are **uncommitted**, together with the other Stage E edits, because the authority module is not fully green
(see section 3).

## 3. Remaining failures (not provenance)

- **F1, Stage E test, unsupported argument:**
  `test_real_helper_refuses_other_bindings_and_unrelated_caller[policy]` passes `--policy` to `learning-update-check`. That
  command has no such argument, so argparse exits 2 with usage on stderr instead of
  `children check roots differ from the protected runtime`. The test or the design must decide where a policy binding is
  presented. This needs a primary decision. I did not edit it to fit.
- **F2, production defect (separate reviewed step):** `test_real_protected_entry_reads_other_version_host_hint` crashes in
  `takeover_preflight.read_plan` (~line 369). The expression is
  `service='busy' if live and children.get(row['project_id'], 0) ...` and it raises
  `TypeError: 'NoneType' object is not subscriptable`. This happens when a live host hint exists for a root that has **no
  active registry row** (`row is None`). The helper then dies with a traceback instead of returning a clean report or
  refusal. The fixture is also inconsistent here: the hint's scope names the ledger's project_a id, but the root is the owner's
  unregistered project. Even so, an unregistered root with a live hint must not crash production.

## 4. Tests run (tools/run-tests.sh, COCOLO_SKIP_REAL_PODMAN=1)

- codex `tests.test_runner_check_authority`. Before: every positive was refused with `predecessor_unverified`, and the
  diagnostic run reproduced that in 22 subtests. After: 26 tests, 2 failures (F1, F2), 128 s.
- codex `tests.test_u20_helper_corrections tests.test_session_guard tests.test_audit_a4r_runner.ChildrenCheck`
  `tests.test_golive_git_inventory tests.test_lifetime_cap_guard tests.test_golive_activation`: 78 tests OK, 39 s.
- root `test_generate_test_metadata`: 8 tests OK, 10 s.

## 5. Assertions changed (old -> new)

- `protected_runner_check`: new fixture assertions. The authorizer exits 0, and the authorized digest equals the fixture
  runtime digest. No existing assertion was removed.
- host-hint positive: `unreadable is False; would_replace is True` -> the same, plus `refused is False`.
